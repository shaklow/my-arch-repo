"""One-way retirement of exact legacy builds from the main aarch64 index."""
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


def retirement_names(packages):
    names = {name for name, filename in RETIRED.items()
             if packages.get(name, {}).get("%FILENAME%") == filename}
    if not names:
        return []
    if not {"linux-erhai", "linux-erhai-headers", "erhai-boot"} <= packages.keys():
        raise ValueError("Missing replacement kernel, headers or boot manager")
    for name, fields in packages.items():
        if name in names:
            continue
        for dep in fields.get("%DEPENDS%", "").splitlines():
            if re.split(r"[<>=]", dep, 1)[0] in names:
                raise ValueError(f"{name} still depends on {dep}")
    return sorted(names)


if __name__ == "__main__":
    db, files = (indexed_packages(Path(p)) for p in sys.argv[1:])
    if not db or db != files:
        raise SystemExit("Require matching nonempty .db and .files indexes")
    for name in retirement_names(db):
        print(name)
