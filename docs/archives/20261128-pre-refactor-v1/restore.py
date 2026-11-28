"""Verify or restore the November 2026 evidence checkpoint in a local checkout."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess


CATALOG = Path(__file__).resolve().parent


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(2 ** 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_members(destination, manifest, expected_count, allow_missing):
    checked_dirs = {destination}
    count = 0
    with gzip.open(manifest, "rt", encoding="utf-8") as stream:
        for line in stream:
            digest, name = line.rstrip("\n").split("  ", 1)
            if Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError(f"Invalid archive member path: {name}")
            path = destination / name
            for parent in path.parents:
                if parent in checked_dirs:
                    break
                if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                    raise ValueError(f"Unexpected directory type: {parent}")
                checked_dirs.add(parent)
            try:
                mode = path.lstat().st_mode
            except FileNotFoundError:
                if not allow_missing:
                    raise
            else:
                if not stat.S_ISREG(mode) or sha256(path) != digest:
                    raise ValueError(f"Evidence content or file type differs: {name}")
            count += 1
    if count != expected_count:
        raise ValueError(f"Expected {expected_count} manifest entries, read {count}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True,
                        help="An existing checkout or an empty directory")
    parser.add_argument("--regression-inputs", action="store_true",
                        help="Use the companion archive of historical offline test inputs")
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--archive", type=Path, help="Restore from the .tar.zst archive")
    operation.add_argument("--verify-only", action="store_true", help="Verify all restored files")
    args = parser.parse_args()
    destination = args.destination.resolve(strict=True)
    if not destination.is_dir():
        parser.error("Destination must be a directory")
    catalog_name = "regression-inputs.json" if args.regression_inputs else "checkpoint.json"
    meta = json.loads((CATALOG / catalog_name).read_text())
    manifest = CATALOG / meta["member_manifest"]
    if sha256(manifest) != meta["member_manifest_sha256"]:
        raise ValueError("Checkpoint member manifest SHA-256 differs")
    if args.archive:
        archive = args.archive.resolve(strict=True)
        if archive.stat().st_size != meta["archive_bytes"] or sha256(archive) != meta["archive_sha256"]:
            raise ValueError("Archive size or SHA-256 differs")
        check_members(destination, manifest, meta["member_count"], allow_missing=True)
        # libarchive skips existing files. The preflight checked every overlapping file.
        subprocess.run(["bsdtar", "-xkf", os.fspath(archive), "-C", os.fspath(destination)], check=True)
    check_members(destination, manifest, meta["member_count"], allow_missing=False)
    print(f"Verified {meta['member_count']} evidence files in {destination}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
