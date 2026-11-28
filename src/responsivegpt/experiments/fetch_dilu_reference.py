"""Fetch only content-hash-pinned public DiLu reference sources."""

import argparse
from pathlib import Path

import requests

from ..application.dilu_protocol import UPSTREAM_COMMIT
from .import_dilu_seed import git_blob_sha
from .run_dilu_closed_loop import UPSTREAM_FILES


AGENT_FILES = {
    "dilu/driver_agent/driverAgent.py": "91888022745e4edbb9dff5e0528f5d6bf3498713",
    "dilu/driver_agent/reflectionAgent.py": "dd5982720fed51f3bc13d6f98742ee60ec307a1e",
    "dilu/driver_agent/vectorStore.py": "1bf8d2a10b40595194fd918d24a8c73be8a0fae1",
}
REFERENCE_FILES = {**UPSTREAM_FILES, **AGENT_FILES}


def verify_reference(root):
    root = Path(root)
    for name, digest in REFERENCE_FILES.items():
        if git_blob_sha((root / name).read_bytes()) != digest:
            raise ValueError(f"Unverified DiLu reference file: {name}")
    return root


def fetch_reference(root):
    root = Path(root)
    # Check existing files before downloading anything; never overwrite changes.
    missing = []
    for name, digest in REFERENCE_FILES.items():
        target = root / name
        if target.exists():
            if git_blob_sha(target.read_bytes()) != digest:
                raise ValueError(f"Existing DiLu reference differs: {name}")
        else:
            missing.append((name, digest))
    for name, digest in missing:
        url = f"https://raw.githubusercontent.com/PJLab-ADG/DiLu/{UPSTREAM_COMMIT}/{name}"
        response = requests.get(url, timeout=(5, 30))
        response.raise_for_status()
        if git_blob_sha(response.content) != digest:
            raise ValueError(f"Downloaded DiLu source hash differs: {name}")
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(response.content)
    verify_reference(root)
    return len(missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream_root", required=True)
    parser.add_argument("--verify_only", action="store_true")
    args = parser.parse_args()
    count = 0 if args.verify_only else fetch_reference(args.upstream_root)
    verify_reference(args.upstream_root)
    print(f"Verified {len(REFERENCE_FILES)} pinned sources; downloaded {count}")


if __name__ == "__main__":
    main()
