"""Immutable frame-phase journal; request costs and user state never roll back."""
from pathlib import Path
from contextlib import contextmanager
import sqlite3,json,zlib
from ..domain.preference_state import canonical,content_hash,identifier
from .atomic_io import atomic_json

PHASES=('before_retrieval','before_reactive','after_reactive','checked','outcome','postwork','complete')


def pack_body(body):
    """Lossless bounded-frame storage; canonical content hashes stay unchanged."""
    text=canonical(body)
    return sqlite3.Binary(zlib.compress(text.encode(),level=6)) if len(text.encode())>=2048 else text


def unpack_body(raw):
    return json.loads(zlib.decompress(raw).decode() if isinstance(raw,bytes) else raw)


class ExecutionStore:
    def __init__(self,path,*,run_id,identity_hash,create=False):
        self.path=Path(path).resolve();self.run_id=run_id
        owner=dict(schema_version='execution_journal_v2_lossless_zlib',run_id=run_id,identity_hash=identity_hash)
        marker=self.path.with_suffix('.owner.json')
        if create:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.path.open('xb'):pass
            with sqlite3.connect(self.path) as db:
                db.executescript('''CREATE TABLE owner(body TEXT NOT NULL);
                CREATE TABLE phases(frame_id INTEGER NOT NULL,phase TEXT NOT NULL,body TEXT NOT NULL,body_hash TEXT NOT NULL,PRIMARY KEY(frame_id,phase));
                CREATE TABLE meta(key TEXT PRIMARY KEY,body TEXT NOT NULL,body_hash TEXT NOT NULL);
                CREATE TABLE stops(seq INTEGER PRIMARY KEY AUTOINCREMENT,frame_id INTEGER NOT NULL,body TEXT NOT NULL);''')
                db.execute('INSERT INTO owner VALUES (?)',(canonical(owner),))
            atomic_json(marker,owner)
        if not self.path.exists() or json.loads(marker.read_text())!=owner:raise ValueError('Execution owner mismatch; preserve existing evidence')
        with self.transaction() as db:
            if json.loads(db.execute('SELECT body FROM owner').fetchone()[0])!=owner:raise ValueError('Corrupt execution owner')

    @contextmanager
    def transaction(self):
        db=sqlite3.connect(self.path,timeout=15,isolation_level=None);db.row_factory=sqlite3.Row
        db.execute('PRAGMA synchronous=FULL')
        try:
            db.execute('BEGIN IMMEDIATE');yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()

    def _put(self,db,frame,phase,body):
        if type(frame) is not int or frame<0 or phase not in PHASES:raise ValueError('Invalid frame-phase identity')
        digest=content_hash(body);prior=db.execute('SELECT body_hash FROM phases WHERE frame_id=? AND phase=?',(frame,phase)).fetchone()
        if prior:
            if prior['body_hash']!=digest:raise ValueError('Immutable frame-phase conflict')
            return
        db.execute('INSERT INTO phases VALUES (?,?,?,?)',(frame,phase,pack_body(body),digest))

    def put(self,frame,phase,body):
        with self.transaction() as db:self._put(db,frame,phase,body)

    def get(self,frame,phase):
        with self.transaction() as db:
            row=db.execute('SELECT body,body_hash FROM phases WHERE frame_id=? AND phase=?',(frame,phase)).fetchone()
        if row is None:return None
        body=unpack_body(row['body'])
        if content_hash(body)!=row['body_hash']:raise ValueError('Corrupt immutable frame-phase body')
        return body

    def checkpoint(self):
        with self.transaction() as db:
            row=db.execute("SELECT body,body_hash FROM meta WHERE key='checkpoint'").fetchone()
        if row is None:return None
        body=unpack_body(row['body'])
        if content_hash(body)!=row['body_hash']:raise ValueError('Corrupt checkpoint projection')
        return body

    def complete(self,frame,checkpoint):
        with self.transaction() as db:
            self._put(db,frame,'complete',checkpoint)
            db.execute("INSERT OR REPLACE INTO meta VALUES ('checkpoint',?,?)",(canonical(checkpoint),content_hash(checkpoint)))

    def session_runtime(self,frame):
        with self.transaction() as db:
            row=db.execute("SELECT body,body_hash FROM phases WHERE frame_id<=? AND phase IN ('before_retrieval','before_reactive','after_reactive') ORDER BY frame_id DESC,CASE phase WHEN 'after_reactive' THEN 2 WHEN 'before_reactive' THEN 1 ELSE 0 END DESC LIMIT 1",(frame,)).fetchone()
        if row is None:return None
        body=unpack_body(row['body'])
        if content_hash(body)!=row['body_hash']:raise ValueError('Corrupt runtime checkpoint phase')
        return body['session_runtime']

    def stop(self,frame,body):
        with self.transaction() as db:db.execute('INSERT INTO stops(frame_id,body) VALUES (?,?)',(frame,canonical(body)))

    def rows(self,phase):
        # Streaming cursor, no whole-trajectory list materialization.
        db=sqlite3.connect('file:'+str(self.path)+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
        try:
            for row in db.execute('SELECT frame_id,body,body_hash FROM phases WHERE phase=? ORDER BY frame_id',(phase,)):
                body=unpack_body(row['body'])
                if content_hash(body)!=row['body_hash']:raise ValueError('Corrupt execution trace')
                yield row['frame_id'],body
        finally:db.close()
