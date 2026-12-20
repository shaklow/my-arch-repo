"""Build stable gSlapper releases on ARM64, using only our local recipe."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

from repo_index import indexed_packages

RECIPE = Path(__file__).resolve().parents[1] / 'packaging/gslapper/PKGBUILD'


def fetch(url):
    return sp.check_output(['curl', '-fsSL', '--retry', '3', '--max-time', '60', url], text=True)


def recipe_for(release, upstream):
    tag = release['tag_name']
    if release['draft'] or release['prerelease'] or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag):
        raise ValueError(f'not a stable gSlapper tag: {tag}')
    version = tag[1:]
    # The tag's PKGBUILD predates creation of its tarball. The maintainer
    # publishes the matching hash on the default branch after tagging.
    hashes = re.findall(r"^sha256sums=\('([a-f0-9]{64})'\)$", upstream, re.M)
    if len(hashes) != 1 or f'pkgver={version}' not in upstream.splitlines():
        raise ValueError(f'waiting for the upstream PKGBUILD checksum for {tag}')
    template = RECIPE.read_text()
    if f'pkgver={version}' in template.splitlines():
        if f"sha256sums=('{hashes[0]}')" not in template.splitlines():
            raise ValueError('checksum changed for pinned release')
        return template
    recipe = re.sub(r'^pkgver=.*$', f'pkgver={version}', template, flags=re.M)
    recipe = re.sub(r'^pkgrel=.*$', 'pkgrel=1', recipe, flags=re.M)
    return re.sub(r'^sha256sums=.*$', f"sha256sums=('{hashes[0]}')", recipe, flags=re.M)


def stage(database, assets):
    release = json.loads(fetch('https://api.github.com/repos/Nomadcxx/gSlapper/releases/latest'))
    upstream = fetch('https://raw.githubusercontent.com/Nomadcxx/gSlapper/HEAD/PKGBUILD')
    recipe = recipe_for(release, upstream)
    version = release['tag_name'][1:] + '-' + re.search(r'^pkgrel=([0-9]+)$', recipe, re.M)[1]
    filename = f'gslapper-{version}-aarch64.pkg.tar.zst'
    current = indexed_packages(database).get('gslapper')
    if current:
        order = int(sp.check_output(['vercmp', version, current['%VERSION%']]))
        if order < 0:
            raise ValueError('refusing gSlapper downgrade')
        if not order and {filename, filename + '.sig'} <= set(assets.read_text().splitlines()):
            print(f'{filename} already published')
            return
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / 'PKGBUILD').write_text(recipe)
        sp.run(['makepkg', '-s', '--noconfirm'], env=dict(os.environ, PKGEXT='.pkg.tar.zst'),
               cwd=work, check=True)
        shutil.copyfile(work / filename, database.parent / filename)


if __name__ == '__main__':
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
