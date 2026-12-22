"""Rebuild the Erhai variant for the stable Arch Linux ARM libinput package."""
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

from repo_index import indexed_packages

RECIPE = Path(__file__).resolve().parents[1] / 'packaging/libinput-erhai'
ARCH = 'https://gitlab.archlinux.org/archlinux/packaging/packages/libinput/-/raw'


def target(version):
    match = re.fullmatch(r'([0-9]+\.[0-9]+\.[0-9]+)-([1-9][0-9]*)', version)
    if not match:
        raise ValueError(f'review libinput version {version!r}')
    # Reserve the fractional release for local patch revisions.
    revision = re.search(r'^pkgrel=\d+\.(\d+)$', (RECIPE / 'PKGBUILD').read_text(), re.M)[1]
    return f'{version}.{revision}'


def recipe_for(version, arch):
    release = target(version)
    ver, rel = version.split('-')
    for field, expected in [('pkgver', ver), ('pkgrel', rel)]:
        if re.findall(rf'^{field}=(.*)$', arch, re.M) != [expected]:
            raise ValueError('unexpected Arch recipe version')
    hashes = re.findall(r"^b2sums=\('([a-f0-9]{128})'\)$", arch, re.M)
    if len(hashes) != 1:
        raise ValueError('review Arch source checksums')
    template = (RECIPE / 'PKGBUILD').read_text()
    template = re.sub(r'^pkgver=.*$', f'pkgver={ver}', template, flags=re.M)
    template = re.sub(r'^pkgrel=.*$', 'pkgrel=' + release.split('-')[1], template, flags=re.M)
    return re.sub(r"^b2sums=\('[a-f0-9]{128}'", f"b2sums=('{hashes[0]}'", template, flags=re.M)


def stage(database, assets, force=False):
    upstream = sp.check_output(['pacman', '-Sp', '--print-format', '%n %v',
                                '--nodeps', '--nodeps', 'extra/libinput'], text=True)
    version, = [line.split()[1] for line in upstream.splitlines() if line.startswith('libinput ')]
    release = target(version)
    filename = f'libinput-erhai-{release}-aarch64.pkg.tar.zst'
    current = indexed_packages(database).get('libinput-erhai')
    if current:
        order = int(sp.check_output(['vercmp', release, current['%VERSION%']]))
        if order < 0:
            print('Ignoring older ARM mirror version', version)
            return
        if not order and not force and {filename, filename + '.sig'} <= set(assets.read_text().splitlines()):
            print(filename, 'already published')
            return
    arch = sp.check_output(['curl', '-fsSL', '--retry', '3', '--max-time', '60',
                            f'{ARCH}/{version}/PKGBUILD'], text=True)
    recipe = recipe_for(version, arch)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = dict(os.environ, PKGEXT='.pkg.tar.zst', GNUPGHOME=str(work / 'keys'))
        (work / 'keys').mkdir(mode=0o700)
        sp.run(['gpg', '--batch', '--import', RECIPE / 'upstream.asc'], env=env, check=True)
        for name in ('edge-drag.patch', 'test.c'):
            shutil.copyfile(RECIPE / name, work / name)
        (work / 'PKGBUILD').write_text(recipe)
        sp.run(['makepkg', '-s', '--noconfirm', '--check'], cwd=work, env=env, check=True)
        pkg = work / filename
        files = sp.check_output(['bsdtar', '-tf', pkg], text=True).splitlines()
        if 'usr/lib/libinput.so.10' not in files:
            raise ValueError('review libinput SONAME change')
        shutil.copyfile(pkg, database.parent / filename)


if __name__ == '__main__':
    stage(Path(sys.argv[1]), Path(sys.argv[2]), '--force' in sys.argv[3:])
