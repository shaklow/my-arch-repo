"""BgPicker-only fast path. Uses the same trusted release policy and repo-add as the regular builder."""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from repo_index import indexed_packages
import verified_release_input as policy

spec = importlib.util.spec_from_file_location("mirror", ROOT / "scripts/r2/sync.py")
mirror = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mirror)
ARCHES = policy.ARCHES
PACKAGE = policy.PACKAGE
REPO = mirror.REPO
KEY = mirror.KEY
INDEX = "myarchrepo"
EXT = (".db", ".files")
DIST = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "bgpicker-fast-import"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def curl(*args):
    # No source asset or subprocess sees a repository write/signing credential.
    return subprocess.check_output(["curl", "-fsSL", "--proto", "=https", "--retry", "3", "--max-time", "120", *args],
                                   env=public_env())


def public_env():
    return {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN", "GPG_PRIVATE_KEY")
            and not k.startswith("AWS_")}


def get(repo, path):
    return json.loads(curl(f"https://api.github.com/repos/{repo}/{path}"))


def isolate(arch):
    selected = [s for s in json.loads((ROOT / "pkgs/github-releases.json").read_text())
                if s.get("repository") == policy.REPO and s.get("arch") == arch]
    expected = {"repository": policy.REPO, "packages": [PACKAGE], "arch": arch, "policy": policy.POLICY}
    check(arch in ARCHES and selected == [expected], "BgPicker source is disabled or changed")
    return expected


def manifest(arch):
    data = get(REPO, f"releases/tags/packages-{arch}")
    check(data["tag_name"] == "packages-" + arch and not data["draft"], "missing production release")
    return {a["name"]: a["digest"] for a in data["assets"] if a["state"] == "uploaded"}


def keyring(path):
    path.mkdir(mode=0o700)
    # Convert the checked-in armored public key; no secret-key agent is needed.
    subprocess.run(["gpg","--batch","--homedir",path,"--dearmor","--output",path/"pubring.gpg",
                    ROOT/"myarchrepo.gpg"],check=True,env=public_env())


def untouched(packages):
    return {k:v for k,v in packages.items() if k != PACKAGE}


def await_release(announced, attempts=18):
    check(not announced or re.fullmatch(r"[1-9][0-9]{0,18}", announced), "invalid source run id")
    api = lambda path: get(policy.REPO, path)
    release = policy.newest(api)
    if release is None: return None
    version, commit, run, assets = policy.identify(release)
    if announced and str(run) != announced:
        print("Notification superseded by another release; no action.")
        return None
    # Source sends the notification after publication but just before its own
    # workflow finishes. Do not accept assets from an unfinished/failed run.
    for i in range(attempts):
        state = api(f"actions/runs/{run}")
        check(state["head_sha"] == commit and state["path"] == policy.WORKFLOW, "unexpected build")
        if state["status"] == "completed":
            check(state["conclusion"] == "success", "source package tests did not pass")
            break
        if i+1 == attempts: raise ValueError("source run did not finish in time; normal poll retained")
        time.sleep(5)
    return release, version, assets


def prepare(announced=""):
    DIST.mkdir(exist_ok=False)
    result = await_release(announced)
    if not result:
        (DIST / "state.json").write_text("{}")
        return
    release, version, inputs = result
    home = DIST / "public"; keyring(home)
    record = {}
    for arch in ARCHES:
        src = isolate(arch)
        tag = f"packages-{arch}"
        data = manifest(arch)
        dest = DIST / arch; dest.mkdir()
        indexes = []
        for ext in EXT:
            name = INDEX + ext
            for suffix in ("", ".sig"):
                asset = name + ".tar.gz" + suffix
                check(data.get(asset) and data[asset] == data.get(name+suffix), "incomplete signed index aliases")
                path = mirror.download(tag, asset, dest)
                check("sha256:"+mirror.sha(path) == data[asset], "index changed during read")
            mirror.verify(dest/(name+".tar.gz"), home)
            indexes.append(indexed_packages(dest/(name+".tar.gz")))
        check(indexes[0] and indexes[0] == indexes[1], "empty or inconsistent production indexes")
        package = f"{PACKAGE}-{version}-{arch}.pkg.tar.zst"
        digest = inputs[package][1]
        # The shared strict importer rechecks branch/tag/commit, dual native
        # install proofs, hashes, recipe/ABI, ELF and monotonic package versions.
        policy.stage(src, dest/(INDEX+".db.tar.gz"), indexes[0], set(data), curl)
        staged = list(dest.glob("*.pkg.tar.*"))
        old = indexes[0].get(PACKAGE, {})
        if not staged:
            check(old.get("%FILENAME%") == package and old.get("%SHA256SUM%") == digest
                  and data.get(package) == "sha256:"+digest and package+".sig" in data,
                  "staged revision changed or not eligible")
        else:
            check(staged == [dest/package] and mirror.sha(staged[0]) == digest, "refusing mixed/stale release")
            if package in data: check(data[package] == "sha256:"+digest, "immutable package bytes changed")
            if package+".sig" in data:
                sig = mirror.download(tag, package+".sig", dest)
                check(data[sig.name] == "sha256:"+mirror.sha(sig), "existing signature changed")
                mirror.verify(staged[0], home)
        record[arch] = {"package":package, "sha":digest, "stage":bool(staged),
                        "indexes": {k:v for k,v in data.items() if k in
                        {INDEX+e+z+s for e in EXT for z in ("",".tar.gz") for s in ("",".sig")}},
                        "present": [n for n in (package, package+".sig") if n in data]}
    (DIST/"state.json").write_text(json.dumps(record))
    print(f"{version}: both signed starting indexes and native package proofs checked.")


def sign():
    state = json.loads((DIST/"state.json").read_text())
    if not any(v["stage"] for v in state.values()): return
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(public_env(), GNUPGHOME=tmp)
        private = os.environ.pop("GPG_PRIVATE_KEY")
        subprocess.run(["gpg","--batch","--import"], input=base64.b64decode("".join(private.split()),validate=True), env=env, check=True)
        del private
        subprocess.run(["gpg","--batch","--list-secret-keys",KEY], env=env, check=True, stdout=subprocess.DEVNULL)
        for arch, row in state.items():
            if not row["stage"]: continue
            dest = DIST/arch; package = dest/row["package"]
            before = indexed_packages(dest/(INDEX+".db.tar.gz"))
            prior_members = {ext: mirror.non_bgpicker_members(dest/(INDEX+ext+".tar.gz")) for ext in EXT}
            check(mirror.sha(package) == row["sha"], "staged bytes changed")
            if not (dest/(package.name+".sig")).exists():
                subprocess.run(["gpg","--batch","--no-armor","--local-user",KEY,"--detach-sign",package],env=env,check=True)
            mirror.verify(package,DIST/"public")
            # No unrelated source, update, retirement or cleanup code executes.
            subprocess.run(["repo-add","-s","-k",KEY,"--include-sigs",INDEX+".db.tar.gz",package.name],
                           cwd=dest,env=env,check=True)
            for ext in EXT:
                db = dest/(INDEX+ext+".tar.gz")
                mirror.verify(db,DIST/"public")
                after = indexed_packages(db)
                check(untouched(before) == untouched(after) and prior_members[ext] == mirror.non_bgpicker_members(db)
                      and after[PACKAGE]["%FILENAME%"] == package.name
                      and after[PACKAGE]["%SHA256SUM%"] == row["sha"] and
                      base64.b64decode(after[PACKAGE]["%PGPSIG%"],validate=True) == (dest/(package.name+".sig")).read_bytes(),
                      "unexpected signed index change")


def upload():
    state = json.loads((DIST/"state.json").read_text())
    for arch, row in state.items():
        if not row["stage"]: continue
        current = manifest(arch)
        check(all(current.get(k)==v for k,v in row["indexes"].items()), "signed base moved; retry")
        dest = DIST/arch
        # Upload both new package/signature pairs before either index. Never
        # replace immutable package or signature assets when resuming.
        for name in (row["package"], row["package"]+".sig"):
            file = dest/name
            if name in current:
                check(current[name] == "sha256:"+mirror.sha(file), "refusing to overwrite existing package/signature")
            else:
                subprocess.run(["gh","release","upload","packages-"+arch,"--repo",REPO,str(file)],check=True)
    for arch, row in state.items():
        if not row["stage"]: continue
        dest = DIST/arch
        # gh must see real archive basenames for both pacman aliases.
        out = dest/"aliases"; out.mkdir()
        files = []
        for ext in (".files",".db"):
            for suffix in (".sig",""):
                file = dest/(INDEX+ext+".tar.gz"+suffix)
                alias = out/(INDEX+ext+suffix); shutil.copyfile(file,alias)
                files.extend([str(file),str(alias)])
        subprocess.run(["gh","release","upload","packages-"+arch,"--repo",REPO,"--clobber",*files],check=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=("prepare","sign","upload"))
    args=p.parse_args()
    if args.phase == "prepare": prepare(os.environ.get("SOURCE_RUN_ID",""))
    elif args.phase == "sign": sign()
    else: upload()


if __name__ == "__main__":
    main()
