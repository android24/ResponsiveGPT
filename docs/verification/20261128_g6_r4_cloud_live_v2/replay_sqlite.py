"""Replay captured WAL in scratch space; retain original evidence byte-for-byte."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

HERE = Path(__file__).resolve().parent
RAW = HERE / 'raw'
DEST = HERE / 'replayed-sqlite'
assert not DEST.exists()
DEST.mkdir()
records = []
for source in sorted(RAW.rglob('*.sqlite')):
    wal = source.with_name(source.name + '-wal')
    if not wal.exists() or wal.stat().st_size == 0:
        continue
    relative = source.relative_to(RAW)
    target = DEST / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    originals = [source] + [p for suffix in ('-wal', '-shm')
                            if (p := source.with_name(source.name + suffix)).exists()]
    fingerprints = {str(p.relative_to(RAW)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in originals}
    with tempfile.TemporaryDirectory(prefix='g6-v7-wal-replay-') as scratch:
        scratch = Path(scratch)
        for path in originals:
            shutil.copy2(path, scratch / path.name)
        with sqlite3.connect((scratch / source.name).as_uri() + '?mode=ro', uri=True) as db:
            assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            with sqlite3.connect(target) as output:
                db.backup(output)
                assert output.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
                attempts = output.execute('SELECT count(*) FROM attempts').fetchone()[0] if source.name == 'requests.sqlite' else None
        assert all(hashlib.sha256((RAW/name).read_bytes()).hexdigest() == digest
                   for name, digest in fingerprints.items())
    records.append(dict(source=str(relative), source_members=fingerprints,
                        replayed_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                        attempts=attempts, integrity='ok'))
(HERE / 'sqlite-replay.json').write_text(json.dumps(dict(
    purpose='Read durable interrupted-slot WAL without changing captured evidence',
    databases=records), indent=2)+'\n')
print(json.dumps(dict(replayed_databases=len(records), records=records)))
