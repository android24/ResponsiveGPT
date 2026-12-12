"""Restore only hash-pinned gate/R4 fixture files from a local archive."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def restore(source, *, install=False):
    pending = []
    members = (HERE / 'restore-inputs.sha256').read_text().splitlines()
    for record in members:
        expected, name = record.split('  ', 1)
        dest = ROOT / name
        if dest.resolve() != dest or ROOT not in dest.parents or '..' in dest.parts:
            raise ValueError(f'Non-local destination: {name}')
        path = dest if dest.exists() else source / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Missing or changed input: {name}')
        if not dest.exists():
            pending.append((path, dest, expected))
    if install:
        for path, dest, expected in pending:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=dest.parent) as tmp:
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != expected:
                    raise ValueError(f'Source changed: {path}')
                tmp.write(data)
                tmp.flush()
                os.fchmod(tmp.fileno(), 0o444)
                os.link(tmp.name, dest)  # Atomic create; never replace an existing file.
    return dict(verified=len(members), missing_before=len(pending),
                installed=len(pending) if install else 0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--install', action='store_true')
    args = parser.parse_args()
    print(json.dumps(restore(args.source.resolve(), install=args.install)))
