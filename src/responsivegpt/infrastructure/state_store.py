"""Run-owned SQLite authority. Only PreferenceCommitter receives a write capability."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from urllib.parse import quote
from ..domain.preference_state import PreferenceState, identifier
from .atomic_io import atomic_json

DDL = '''
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE profiles(user_id TEXT PRIMARY KEY,version INTEGER NOT NULL,body TEXT NOT NULL,content_hash TEXT NOT NULL,intent_version INTEGER NOT NULL DEFAULT 0,last_time REAL NOT NULL DEFAULT 0);
CREATE TABLE versions(user_id TEXT NOT NULL,version INTEGER NOT NULL,body TEXT NOT NULL,content_hash TEXT NOT NULL,PRIMARY KEY(user_id,version));
CREATE TABLE feedback(user_id TEXT NOT NULL,feedback_id TEXT NOT NULL,body_hash TEXT NOT NULL,body TEXT NOT NULL,status TEXT NOT NULL,reason TEXT NOT NULL,consumed_version INTEGER,validated_version INTEGER,PRIMARY KEY(user_id,feedback_id));
CREATE TABLE decisions(user_id TEXT NOT NULL,decision_id TEXT NOT NULL,body TEXT NOT NULL,body_hash TEXT NOT NULL,PRIMARY KEY(user_id,decision_id));
CREATE TABLE intents(user_id TEXT NOT NULL,dimension TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(user_id,dimension));
CREATE TABLE audits(sequence INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT NOT NULL,action TEXT NOT NULL,body TEXT NOT NULL);
CREATE TABLE proposals(user_id TEXT NOT NULL,proposal_id TEXT NOT NULL,body_hash TEXT NOT NULL,result TEXT NOT NULL,PRIMARY KEY(user_id,proposal_id));
'''

class StateStore:
    def __init__(self, path, *, run_id, read_only=False, create=False):
        self.path = Path(path).resolve()
        if not identifier(run_id):
            raise ValueError('State store requires an explicit run identity')
        self.run_id = run_id
        self.read_only = read_only
        self.__capability = object()
        owner_path=self.path.with_suffix(self.path.suffix+'.owner.json')
        if create:
            if read_only:
                raise PermissionError('Read-only store cannot initialize')
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive file creation prevents accidental ownership takeover.
            with self.path.open('xb'):
                pass
            with sqlite3.connect(self.path) as db:
                db.executescript(DDL)
                db.executemany('INSERT INTO meta VALUES (?,?)', [('schema','preference_store_v1'),('run_id',run_id)])
            atomic_json(owner_path,{'schema':'preference_store_v1','run_id':run_id})
        if not self.path.is_file():
            raise FileNotFoundError('Explicit new store or migration required')
        if json.loads(owner_path.read_text())!={'schema':'preference_store_v1','run_id':run_id}:
            raise ValueError('State store external owner mismatch; recovery prohibited')
        if not read_only:
            # Opening a verified owned store may roll back a hot journal after
            # process death. A read-only handle cannot perform that recovery.
            with sqlite3.connect(self.path,timeout=10) as recovery:
                recovery.execute('SELECT count(*) FROM sqlite_master').fetchone()
        with self.connection() as db:
            meta = dict(db.execute('SELECT key,value FROM meta'))
            if ({k:meta.get(k) for k in ('schema','run_id')} != {'schema':'preference_store_v1','run_id':run_id}
                or set(meta)-{'schema','run_id','learning_protocol','update_rule'}
                or ('learning_protocol' in meta)!=('update_rule' in meta)
                or 'learning_protocol' in meta and (meta['learning_protocol'] not in ('adaptation','online_predict_then_feedback')
                    or meta['update_rule'] not in ('transparent','risk_conditioned'))):
                raise ValueError('State store schema/owner mismatch')

    @contextmanager
    def connection(self):
        db = sqlite3.connect('file:' + quote(str(self.path), safe='/') + '?mode=ro', uri=True, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        try:
            yield db
        finally:
            db.rollback()
            db.close()

    def _writer_capability(self):
        if self.read_only:
            raise PermissionError('Frozen evaluation has no state write capability')
        return self.__capability

    @contextmanager
    def _transaction(self, capability):
        if self.read_only or capability is not self.__capability:
            raise PermissionError('State mutation requires committer capability')
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA synchronous=FULL')
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def load(self, user_id, db=None):
        if db is None:
            with self.connection() as connection:
                return self.load(user_id, connection)
        row = db.execute('SELECT * FROM profiles WHERE user_id=?',(user_id,)).fetchone()
        if row is None:
            raise KeyError('Unknown preference user')
        state = PreferenceState.create(user_id, json.loads(row['body']), row['version'])
        if state.content_hash != row['content_hash']:
            raise ValueError('Corrupt persisted preference hash')
        return state

    def feedback(self, user_id, feedback_id):
        with self.connection() as db:
            row = db.execute('SELECT * FROM feedback WHERE user_id=? AND feedback_id=?',(user_id,feedback_id)).fetchone()
            return dict(row) if row is not None else None

    def records(self, table, user_id):
        if table not in ('versions','feedback','decisions','intents','audits','proposals'):
            raise ValueError('Unsupported state record view')
        with self.connection() as db:
            return [dict(row) for row in db.execute('SELECT * FROM '+table+' WHERE user_id=?',(user_id,))]
