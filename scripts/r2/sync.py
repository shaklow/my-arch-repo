"""Mirror signed pacman snapshots to R2. Keep retired assets on GitHub."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from repo_index import indexed_packages

REPO = "shaklow/my-arch-repo"
KEY = "38E378A8C6A8B675A7409D975E6CB40C1A5C6EF8"
BUCKET = "my-arch-repo"
ENDPOINT = "https://28a516d386bef122285e874e130e9d87.r2.cloudflarestorage.com"
TARGETS = {
    "aarch64": ("packages-aarch64", "myarchrepo"),
    "x86_64": ("packages-x86_64", "myarchrepo"),
    "testing/aarch64": ("packages-erhai-testing-aarch64", "myarchrepo-erhai-testing"),
}


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def public_env():
    return {k: v for k, v in os.environ.items() if not k.startswith('AWS_')}


def download(tag, name, dest):
    if not re.fullmatch(r'[a-zA-Z0-9_@+.-]+', name) or name.startswith('.'):
        raise ValueError(f"Bad asset name {name!r}")
    path = dest / name
    subprocess.run(['curl', '-fsSL', '--proto', '=https', '--retry', '3',
                    '--max-time', '300', '-o', path,
                    f'https://github.com/{REPO}/releases/download/{tag}/{quote(name)}'],
                   env=public_env(), check=True)
    return path


def verify(path, home):
    result = subprocess.check_output(['gpg', '--batch', '--homedir', home,
                                      '--no-auto-key-retrieve', '--status-fd', '1',
                                      '--verify', str(path) + '.sig', path],
                                     text=True, env=public_env())
    if not any(line.startswith('[GNUPG:] VALIDSIG ') and line.split()[-1] == KEY
               for line in result.splitlines()):
        raise ValueError(f'Unexpected signer for {path.name}')


def aws(operation, *args):
    env = {k: v for k, v in os.environ.items() if k != 'GH_TOKEN'}
    out = subprocess.check_output(['aws', '--endpoint-url', ENDPOINT, '--region', 'auto',
                                   '--output', 'json', 's3api', operation, '--bucket', BUCKET,
                                   *args], env=env)
    return json.loads(out or '{}')


def put(path, key, mutable=False):
    digest = sha(path)
    with path.open('rb') as stream:
        md5 = base64.b64encode(hashlib.file_digest(stream, 'md5').digest()).decode()
    cache = 'no-store' if mutable else 'public, max-age=86400'
    aws('put-object', '--key', key, '--body', str(path), '--cache-control', cache,
        '--content-type', 'application/octet-stream', '--content-md5', md5,
        '--metadata', 'sha256=' + digest)
    obj = aws('head-object', '--key', key)
    if obj['ContentLength'] != path.stat().st_size or obj['Metadata']['sha256'] != digest:
        raise ValueError(f'R2 verification failed for {key}')
    print('Published', key, flush=True)


def non_bgpicker_members(path):
    """Content of every unrelated index member, including .files lists."""
    members = {}
    own = set()
    with tarfile.open(path, 'r:gz') as archive:
        for member in archive:
            if member.isdir():
                continue
            if not member.isfile() or member.name in members:
                raise ValueError('Unexpected or duplicate pacman index member')
            data = archive.extractfile(member).read()
            members[member.name] = hashlib.sha256(data).digest()
            if member.name.endswith('/desc') and b'%NAME%\nbgpicker-umbriel\n' in data:
                own.add(member.name.rsplit('/', 1)[0])
    return {k:v for k,v in members.items() if k.rsplit('/', 1)[0] not in own}


def sync(prefix, home, dry, only_bgpicker=False):
    if only_bgpicker and (dry or prefix not in ("aarch64", "x86_64")):
        raise ValueError("The immediate BgPicker mirror is for production architectures only")
    tag, repo = TARGETS[prefix]
    dest = home.parent / prefix
    dest.mkdir(parents=True)
    indexes = {}
    for ext in ('.db', '.files'):
        name = repo + ext
        db = download(tag, name, dest)
        download(tag, name + '.sig', dest)
        verify(db, home)
        indexes[ext] = indexed_packages(db)
    if only_bgpicker:
        # Do not advance an unrelated pending release. Read the actual origin
        # (not a cached CDN response) and compare both previously signed indexes.
        for ext in ('.db', '.files'):
            name = repo + ext
            old = dest / ('previous' + ext)
            for suffix in ('', '.sig'):
                aws('get-object', '--key', prefix + '/' + name + suffix, str(old) + suffix)
            verify(old, home)
            previous = indexed_packages(old)
            without = lambda values: {k:v for k,v in values.items() if k != 'bgpicker-umbriel'}
            if (not previous or without(previous) != without(indexes[ext]) or
                    non_bgpicker_members(old) != non_bgpicker_members(dest/name)):
                raise ValueError(f'Unrelated {prefix} index change: leaving this to the regular mirror')
    packages = indexes['.db']
    if not packages or packages != indexes['.files']:
        raise ValueError(f'Mismatched or empty indexes for {prefix}')
    print(prefix, len(packages), 'signed entries', flush=True)
    existing = set()
    if not dry:
        existing = {o['Key'] for o in aws('list-objects-v2', '--prefix', prefix + '/').get('Contents', [])}
    def matches(key, digest, size):
        if key not in existing:
            return False
        head = aws('head-object', '--key', key)
        return (head.get('Metadata', {}).get('sha256') == digest and
                head['ContentLength'] == size)

    for package_name, metadata in packages.items():
        name = metadata['%FILENAME%']
        key = prefix + '/' + name
        expected = metadata['%SHA256SUM%']
        sig_data = base64.b64decode(metadata['%PGPSIG%'], validate=True)
        if (matches(key, expected, int(metadata['%CSIZE%'])) and
                matches(key + '.sig', hashlib.sha256(sig_data).hexdigest(), len(sig_data))):
            continue
        if only_bgpicker and package_name != 'bgpicker-umbriel':
            raise ValueError(f'Unrelated {prefix} object needs repair; normal mirror must run first')
        path = download(tag, name, dest)
        if sha(path) != expected or path.stat().st_size != int(metadata['%CSIZE%']):
            raise ValueError(f'Size or SHA-256 mismatch for {name}')
        sig = download(tag, name + '.sig', dest)
        if sig.read_bytes() != sig_data:
            raise ValueError(f'Detached signature differs from signed index for {name}')
        verify(path, home)
        if not dry:
            put(path, key)
            put(sig, key + '.sig')
        path.unlink()
    if dry:
        return
    # Only expose the new database after all referenced objects are available.
    for ext in ('.files', '.db'):
        for suffix in ('.tar.gz', ''):
            for sig in ('.sig', ''):
                path = dest / (repo + ext + sig)
                key = prefix + '/' + repo + ext + suffix + sig
                if not matches(key, sha(path), path.stat().st_size):
                    put(path, key, True)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--bgpicker-only', action='store_true', help='Only update BgPicker in the two main indexes; never repair other packages')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / 'gnupg'
        home.mkdir(mode=0o700)
        key = Path(__file__).resolve().parents[2] / 'myarchrepo.gpg'
        subprocess.run(['gpg', '--batch', '--homedir', home, '--import', key],
                       env=public_env(), check=True)
        for prefix in (("aarch64", "x86_64") if args.bgpicker_only else TARGETS):
            sync(prefix, home, args.dry_run, only_bgpicker=args.bgpicker_only)
        if not args.dry_run and not args.bgpicker_only:
            put(key, 'myarchrepo.gpg', True)


if __name__ == '__main__':
    main()
