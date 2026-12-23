"""Generate an empty Erhai metapackage from Denial's signed dependency list."""
import base64
import io
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tarfile
import tempfile

from repo_index import indexed_packages

NAME = 'phonewave-image-erhai'
RECIPE = Path(__file__).resolve().parents[1] / 'packaging' / NAME
BASE = 'https://packages.denialwm.org/phone/aarch64/'
KEY = 'AE4108FA5E91E26BE0EE331E0F5B3AD16E023091'
OPTIONAL_APPS = {'denial-app-files', 'vector5', 'denial-app-browser'}
GRAPHICS = {'mesa-denial': 'mesa', 'vulkan-freedreno-denial': 'vulkan-freedreno',
            'vulkan-mesa-implicit-layers-denial': 'vulkan-mesa-implicit-layers',
            'vulkan-panfrost-denial': None}


def transform(deps):
    if not GRAPHICS.keys() <= set(deps) or 'base' not in deps:
        raise ValueError('Phonewave graphics policy changed, review upstream dependencies')
    result = []
    for dep in deps:
        if not re.fullmatch(r'[a-z0-9@_+.-]+(?:[<>=]+[A-Za-z0-9.+_:-]+)?', dep):
            raise ValueError(f'invalid dependency: {dep}')
        if re.split(r'[<>=]', dep, maxsplit=1)[0] in OPTIONAL_APPS:
            continue
        if dep not in GRAPHICS and re.search('mesa|vulkan|freedreno|panfrost|turnip|phonewave-image', dep):
            raise ValueError(f'unreviewed graphics or recursive dependency: {dep}')
        if name := GRAPHICS.get(dep, dep):
            result.append(name)
    if len(result) != len(set(result)):
        raise ValueError('duplicate dependency')
    return result


def download(name):
    return sp.check_output(['curl', '-fsSL', '--retry', '3', '--max-time', '90',
                            '--max-filesize', '16777216', BASE + name])


def archive(data):
    raw = sp.check_output(['zstd', '-dc'], input=data)
    return tarfile.open(fileobj=io.BytesIO(raw))


def prepare(work):
    with archive(download('denial-phone.db')) as db:
        entry, = (m for m in db if re.fullmatch(r'phonewave-image-[0-9][^/]+/desc', m.name))
        fields = dict(s.split('\n', 1) for s in db.extractfile(entry).read().decode().strip().split('\n\n'))
    version = fields['%VERSION%']
    if not re.fullmatch(r'[0-9][a-zA-Z0-9._+]*-[1-9][0-9]*', version):
        raise ValueError('unexpected Phonewave version')
    pkg = work / 'upstream.zst'
    pkg.write_bytes(download(f'phonewave-image-{version}-any.pkg.tar.zst'))
    sig = work / 'upstream.sig'
    sig.write_bytes(base64.b64decode(fields['%PGPSIG%'], validate=True))
    gpg = ['gpg', '--batch', '--homedir', str(work)]
    sp.run(gpg + ['--import', str(RECIPE / 'denial.asc')], check=True)
    status = sp.check_output(gpg + ['--status-fd=1', '--verify', sig, pkg], text=True)
    if not any(line.startswith('[GNUPG:] VALIDSIG ') and line.endswith(' ' + KEY)
               for line in status.splitlines()):
        raise ValueError('unexpected Denial signer')
    with archive(pkg.read_bytes()) as upstream:
        if set(upstream.getnames()) != {'.PKGINFO', '.MTREE', '.BUILDINFO'}:
            raise ValueError('upstream is no longer an empty metapackage')
        lines = upstream.extractfile('.PKGINFO').read().decode().splitlines()
    if 'pkgname = phonewave-image' not in lines or f'pkgver = {version}' not in lines:
        raise ValueError('signed package and index disagree')
    deps = transform([line[9:] for line in lines if line.startswith('depend = ')])
    (work / 'dependencies').write_text('\n'.join(deps) + '\n')
    (work / 'version').write_text(version.replace('-', ' ') + '\n')
    (work / 'PKGBUILD').write_bytes((RECIPE / 'PKGBUILD').read_bytes())
    print(version, len(deps), 'dependencies')
    return version


def stage(database, assets):
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        version = prepare(work)
        env = dict(os.environ, PKGEXT='.pkg.tar.zst')
        filename = Path(sp.check_output(['makepkg', '--packagelist'], cwd=work, env=env,
                                        text=True).strip()).name
        current = indexed_packages(database).get(NAME)
        if current:
            order = int(sp.check_output(['vercmp', filename.removeprefix(NAME + '-').removesuffix('-aarch64.pkg.tar.zst'),
                                         current['%VERSION%']]))
            if order < 0:
                raise ValueError(f'refusing downgrade from upstream {version}')
            if not order and {filename, filename + '.sig'} <= set(assets.read_text().splitlines()):
                return
        # Dependencies live in the phone repos. Only the empty package is built here.
        sp.run(['makepkg', '--nodeps', '--noconfirm'], cwd=work, env=env, check=True)
        import shutil
        shutil.copyfile(work / filename, database.parent / filename)


if __name__ == '__main__':
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
