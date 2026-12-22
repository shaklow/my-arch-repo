"""Disposable native acceptance test: no production keys, tokens or remote writes."""
import base64
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
from unittest import mock

import instant as imp


def cmd(args, **kw):
    subprocess.run(args, check=True, **kw)


def pkg(dest, name, arch):
    raw = dest / "input.tar"
    with tarfile.open(raw, "w") as tar:
        meta = f"pkgname = {name}\npkgbase = {name}\npkgver = 1-1\npkgdesc = fixture\nbuilddate = 1\npackager = test\nsize = 4\narch = {arch}\n"
        for path, data in [(".PKGINFO",meta.encode()), (f"usr/share/{name}/data", b"test")]:
            item = tarfile.TarInfo(path); item.size=len(data); tar.addfile(item,io.BytesIO(data))
    package = dest / f"{name}-1-1-{arch}.pkg.tar.zst"
    cmd(["zstd","-q","-f",raw,"-o",package]); raw.unlink()
    return package


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); dist=root/"dist"; dist.mkdir()
        home=root/"key"; home.mkdir(mode=0o700)
        env=dict(imp.public_env(), GNUPGHOME=str(home))
        cmd(["gpg","--batch","--passphrase","","--quick-gen-key","isolated BgPicker fixture","ed25519","sign","1d"],env=env)
        key=next(s.split(":")[9] for s in subprocess.check_output(
            ["gpg","--with-colons","--list-keys"],text=True,env=env).splitlines() if s.startswith("fpr:"))
        public=dist/"public"; public.mkdir(mode=0o700)
        (public/"pubring.gpg").write_bytes(subprocess.check_output(["gpg","--export",key],env=env))
        private=base64.b64encode(subprocess.check_output(["gpg","--batch","--export-secret-keys",key],env=env)).decode()
        state={}
        for arch in imp.ARCHES:
            dest=dist/arch; dest.mkdir()
            other=pkg(dest,"unchanged-fixture",arch)
            cmd(["gpg","--batch","--local-user",key,"--detach-sign",other],env=env)
            cmd(["repo-add","-s","-k",key,"--include-sigs","myarchrepo.db.tar.gz",other.name],cwd=dest,env=env)
            package=pkg(dest,imp.PACKAGE,arch)
            state[arch]={"stage":True,"package":package.name,"sha":imp.mirror.sha(package),"indexes":{}}
        (dist/"state.json").write_text(json.dumps(state))
        with mock.patch.object(imp,"DIST",dist),mock.patch.object(imp,"KEY",key),mock.patch.object(imp.mirror,"KEY",key),mock.patch.dict(os.environ,GPG_PRIVATE_KEY=private):
            imp.sign()
            for arch in imp.ARCHES:
                dest=dist/arch
                for ext in imp.EXT:
                    path=dest/(imp.INDEX+ext+".tar.gz")
                    imp.mirror.verify(path,public)
                    fields=imp.indexed_packages(path)
                    assert set(fields)=={imp.PACKAGE,"unchanged-fixture"}
                    row=fields[imp.PACKAGE]; assert row["%SHA256SUM%"]==state[arch]["sha"]
                    assert base64.b64decode(row["%PGPSIG%"])==(dest/(row["%FILENAME%"]+".sig")).read_bytes()
            # Real signed files go to a recording fake gh client rather than a network.
            fake=root/"bin"; fake.mkdir(); gh=fake/"gh"
            log=root/"uploads"
            gh.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$LOG"\n'); gh.chmod(0o755)
            with mock.patch.dict(os.environ,PATH=str(fake)+":"+os.environ["PATH"],LOG=str(log)),mock.patch.object(imp,"manifest",return_value={}):
                imp.upload()
            calls=log.read_text().splitlines()
            assert len(calls)==6 and all("--clobber" not in c for c in calls[:4])
            assert all(imp.PACKAGE in c for c in calls[:4])
            assert all("--clobber" in c and "aliases/myarchrepo." in c for c in calls[4:])
            assert not any("unchanged-fixture" in c for c in calls)
        print("PASS: genuine dual-architecture repo-add/GPG round trip; package pairs before indexes; all unrelated index members unchanged")


if __name__=="__main__": main()
