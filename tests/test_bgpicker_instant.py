"""Fail closed around the dedicated two-architecture handoff."""
import base64
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("instant",ROOT/"packaging/bgpicker/instant.py")
instant = importlib.util.module_from_spec(spec); spec.loader.exec_module(instant)
mirror = instant.mirror
P = instant.PACKAGE


def archive(path, packages):
    with tarfile.open(path,"w:gz") as tar:
        for name,fields in packages.items():
            data = "\n\n".join(k+"\n"+v for k,v in fields.items()).encode()+"\n".encode()
            item = tarfile.TarInfo(name+"-1-1/desc"); item.size=len(data); tar.addfile(item,io.BytesIO(data))


def entry(name):
    data = (name+" fixture package").encode(); sig = ("sig "+name).encode()
    return {"%NAME%":name,"%VERSION%":"1-1","%FILENAME%":name+"-1-1-aarch64.pkg.tar.zst",
            "%PGPSIG%":base64.b64encode(sig).decode(),"%CSIZE%":str(len(data)),
            "%SHA256SUM%":hashlib.sha256(data).hexdigest()}


class Scope(unittest.TestCase):
    def test_reject_bad_notification_before_request(self):
        with mock.patch.object(instant,"get",side_effect=AssertionError("untrusted request")):
            for bad in ("-1","0023","id/32","1;echo","0","1"*40):
                with self.assertRaises(ValueError): instant.await_release(bad)

    def test_stale_or_failed_or_unfinished_notification_does_not_sign(self):
        with mock.patch.object(instant.policy,"newest",return_value={"fixed":True}), \
             mock.patch.object(instant.policy,"identify",return_value=("v","a"*40,123,{})), \
             mock.patch.object(instant,"get") as get:
            self.assertIsNone(instant.await_release("456")); get.assert_not_called()
            run={"head_sha":"a"*40,"path":instant.policy.WORKFLOW,"status":"completed","conclusion":"failure"}
            get.return_value=run
            with self.assertRaisesRegex(ValueError,"did not pass"): instant.await_release("123")
            with mock.patch.dict(run,status="in_progress"):
                with self.assertRaisesRegex(ValueError,"did not finish"): instant.await_release("123",attempts=1)
            with mock.patch.dict(run,conclusion="success"):
                self.assertEqual(instant.await_release("123")[1],"v")

    def test_unconfigured_or_extra_source_cannot_enter_receiver(self):
        for arch in instant.ARCHES: self.assertEqual(instant.isolate(arch)["packages"],[P])
        with self.assertRaises(ValueError): instant.isolate("testing/aarch64")
        row = instant.isolate("aarch64")
        with mock.patch("pathlib.Path.read_text",return_value=json.dumps([row,{"repository":"elsewhere/test","arch":"aarch64","packages":["other"]}])):
            self.assertEqual(instant.isolate("aarch64"),row)
        with mock.patch("pathlib.Path.read_text",return_value=json.dumps([dict(row,packages=[P,"unrelated"])])):
            with self.assertRaises(ValueError): instant.isolate("aarch64")

    def test_workflow_isolation(self):
        y=(ROOT/".github/workflows/bgpicker-import.yml").read_text()
        shared="pacman-publish-mirror-retention"
        self.assertIn(shared,y)
        self.assertIn("queue: max",y)
        for w in ("build","r2","retention-cleanup"):
            self.assertIn(shared,(ROOT/f".github/workflows/{w}.yml").read_text())
        for other in ("erhai_only","force_rebuild","github_releases_only","stage-phonewave","stage-erhai","repo-remove","retention-cleanup.yml"):
            self.assertNotIn(other,y)
        self.assertIn("github.event_name != 'pull_request'",y)
        self.assertNotRegex(y,r'(?m)^  (schedule|workflow_run|pull_request_target):')
        self.assertIn("--bgpicker-only",y)
        for e in (".db",".files"):
            self.assertEqual(instant.untouched({"foo":{"1":2},P:{e:1}}),{"foo":{"1":2}})

    def test_mirror_only_repairs_bgpicker_never_unrelated_or_testing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)/"gnupg"; home.mkdir()
            other=entry("other"); bg=entry(P)
            current={"other":other,P:bg}
            written=[]
            def read(tag,name,dest):
                f=dest/name
                if name in ("myarchrepo.db","myarchrepo.files"): archive(f,current)
                elif name.endswith(".sig"): f.write_bytes(("sig "+(P if name.startswith(P) else "")).encode())
                elif name==bg["%FILENAME%"]: f.write_bytes((P+" fixture package").encode())
                else: self.fail(f"unexpected download {name}")
                return f
            def aws(op,*args):
                if op=="get-object":
                    path=Path(args[-1])
                    if path.suffix==".sig": path.write_bytes(b"sig")
                    else: archive(path,{"other":other})
                    return {}
                if op=="list-objects-v2": return {"Contents":[]}
                self.fail(op)
            with mock.patch.object(mirror,"download",side_effect=read), mock.patch.object(mirror,"verify"), \
                 mock.patch.object(mirror,"aws",side_effect=aws), mock.patch.object(mirror,"put",side_effect=lambda *args:written.append(args[1])):
                with self.assertRaisesRegex(ValueError,"Unrelated"): mirror.sync("aarch64",home,False,only_bgpicker=True)
                self.assertFalse(written)
                with self.assertRaisesRegex(ValueError,"production architectures"): mirror.sync("testing/aarch64",home,False,only_bgpicker=True)
            shutil.rmtree(home.parent/"aarch64")
            def remote(op,*a):
                if op=="list-objects-v2": return {"Contents":[{"Key":"aarch64/"+other["%FILENAME%"]+s} for s in ("",".sig")]}
                if op=="head-object":
                    digest,size=(other["%SHA256SUM%"],int(other["%CSIZE%"]))
                    if a[-1].endswith(".sig"):
                        data=base64.b64decode(other["%PGPSIG%"]); digest,size=hashlib.sha256(data).hexdigest(),len(data)
                    return {"ContentLength":size,"Metadata":{"sha256":digest}}
                return aws(op,*a)
            with mock.patch.object(mirror,"download",side_effect=read), mock.patch.object(mirror,"verify"), \
                 mock.patch.object(mirror,"aws",side_effect=remote), mock.patch.object(mirror,"put",side_effect=lambda *args:written.append(args[1])):
                mirror.sync("aarch64",home,False,only_bgpicker=True)
            self.assertEqual(written[:2],["aarch64/"+bg["%FILENAME%"]+s for s in ("",".sig")])
            self.assertEqual(set(written[2:]),{"aarch64/myarchrepo"+e+t+s for e in (".db",".files") for t in ("",".tar.gz") for s in ("",".sig")})

    def test_upload_noop_and_checks_existing_before_touching_indexes(self):
        with tempfile.TemporaryDirectory() as tmp,mock.patch.object(instant,"DIST",Path(tmp)):
            state=Path(tmp)/"state.json"; state.write_text("{}")
            with mock.patch.object(instant.subprocess,"run") as run:
                instant.upload(); instant.sign(); run.assert_not_called()
            row={"stage":True,"package":"bgpicker.pkg.tar.zst","indexes":{"myarchrepo.db":"sha256:old"}}
            state.write_text(json.dumps({"aarch64":row}))
            with mock.patch.object(instant,"manifest",return_value={"myarchrepo.db":"sha256:new"}),mock.patch.object(instant.subprocess,"run") as run:
                with self.assertRaisesRegex(ValueError,"base moved"): instant.upload()
                run.assert_not_called()

if __name__=="__main__":
    unittest.main()
