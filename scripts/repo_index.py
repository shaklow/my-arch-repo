"""Read package metadata from the pacman repository index."""

import tarfile


def indexed_packages(database):
    if not database.is_file():
        return {}
    with tarfile.open(database, "r:gz") as archive:
        packages = {}
        for member in archive:
            if member.isfile() and member.name.endswith("/desc"):
                with archive.extractfile(member) as entry:
                    sections = entry.read().decode().strip().split("\n\n")
                fields = dict(section.split("\n", 1) for section in sections)
                packages[fields["%NAME%"]] = fields
        return packages
