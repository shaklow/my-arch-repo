"""One-way retirement of exact legacy builds from the signed aarch64 indexes."""
from pathlib import Path
import re
import sys

from repo_index import indexed_packages

RETIRED = {
    f"linux-erhai-{headers}{release}": f"linux-erhai-{headers}{release}-{version}-aarch64.pkg.tar.xz"
    for release, version in (
        ("7.3.7-perpetua-erhai-1", "1_epoch_7.3.7-1"),
        ("7.3.7-perpetua-erhai-2", "1_epoch_7.3.7-2"),
        ("7.3.7-perpetua-erhai-3", "1_epoch_7.3.7-3"),
        ("7.3.7-perpetua-erhai-4", "1_epoch_7.3.7-4"),
        ("7.4.0-rc2-erhai-dev-arch-erhai-v102", "7.4.0rc2-1"),
    )
    for headers in ("", "headers-")
}


TESTING = {
    name: f"{name}-1_epoch_7.3.7-3-aarch64.pkg.tar.xz"
    for name in ("linux-erhai-testing", "linux-erhai-testing-headers")
}


PROMOTED_MESA = {
    "mesa", "vulkan-freedreno", "vulkan-mesa-implicit-layers", "vulkan-swrast",
}


def retirement_names(packages, channel="main"):
    if channel == "testing":
        found = TESTING.keys() & packages.keys()
        if not found:
            return []
        if found == TESTING.keys():
            versions = {packages[n].get("%VERSION%", "") for n in found}
            if len(versions) == 1:
                version = versions.pop()
                if version != "1:7.3.7-3" and re.fullmatch(r"1:\d+\.\d+\.\d+-\d+", version):
                    escaped = version.replace(":", "_epoch_")
                    if all(packages[n].get("%FILENAME%") == f"{n}-{escaped}-aarch64.pkg.tar.xz"
                           for n in found):
                        # Keep testing nonempty until its new kernel is indexed.
                        if all(packages.get(k, {}).get("%FILENAME%") ==
                               f"{k}-1_26.3.2-2.3-aarch64.pkg.tar.xz" for k in PROMOTED_MESA):
                            return check_dependencies(packages, PROMOTED_MESA)
                        return []
        if found != TESTING.keys() or any(
            packages[n].get("%FILENAME%") != TESTING[n] for n in found
        ):
            raise ValueError("Unexpected testing kernel pair")
        if not packages.keys() - found:
            raise ValueError("Refusing to empty testing repository")
        return check_dependencies(packages, found)
    if channel != "main":
        raise ValueError("Unknown channel")
    names = {name for name, filename in RETIRED.items()
             if packages.get(name, {}).get("%FILENAME%") == filename}
    if not names:
        return []
    if not {"linux-erhai", "linux-erhai-headers", "erhai-boot"} <= packages.keys():
        raise ValueError("Missing replacement kernel, headers or boot manager")
    return check_dependencies(packages, names)


def check_dependencies(packages, names):
    for name, fields in packages.items():
        if name in names:
            continue
        for dep in fields.get("%DEPENDS%", "").splitlines():
            if re.split(r"[<>=]", dep, 1)[0] in names:
                raise ValueError(f"{name} still depends on {dep}")
    return sorted(names)


if __name__ == "__main__":
    db, files = (indexed_packages(Path(p)) for p in sys.argv[1:3])
    if not db or db != files:
        raise SystemExit("Require matching nonempty .db and .files indexes")
    for name in retirement_names(db, sys.argv[3] if len(sys.argv) > 3 else "main"):
        print(name)
