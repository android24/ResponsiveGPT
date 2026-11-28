"""Evaluation-only durable receipts and delayed feedback; never a model input."""
from pathlib import Path
from contextlib import contextmanager
import sqlite3,json
from ..domain.preference_state import canonical,content_hash
from .atomic_io import atomic_json


class EvaluationStore:
    def __init__(self,path,*,run_id,target_identity,create=False):
        self.path=Path(path).resolve();self.owner=dict(schema_version='executed_evaluation_v1',run_id=run_id,target_identity=target_identity)
        marker=self.path.with_suffix('.owner.json')
        if create:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.path.open('xb'):pass
            with sqlite3.connect(self.path) as db:
                db.executescript('''CREATE TABLE owner(body TEXT NOT NULL);
                  CREATE TABLE receipts(decision_id TEXT PRIMARY KEY,user_id TEXT NOT NULL,episode_id TEXT NOT NULL,source_time REAL NOT NULL,body TEXT NOT NULL,body_hash TEXT NOT NULL);
                  CREATE TABLE deliveries(feedback_id TEXT PRIMARY KEY,decision_id TEXT NOT NULL,user_id TEXT NOT NULL,arrived_at REAL NOT NULL,body TEXT NOT NULL,body_hash TEXT NOT NULL,result TEXT);''')
                db.execute('INSERT INTO owner VALUES (?)',(canonical(self.owner),))
            atomic_json(marker,self.owner)
        if not self.path.exists() or json.loads(marker.read_text())!=self.owner:raise ValueError('Evaluation owner/hidden-target identity mismatch')
        with self.db() as db:
            if json.loads(db.execute('SELECT body FROM owner').fetchone()[0])!=self.owner:raise ValueError('Corrupt evaluation owner')

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=15,isolation_level=None);db.row_factory=sqlite3.Row
        db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
        try:yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()

    def get(self,decision_id):
        with self.db() as db:row=db.execute('SELECT body,body_hash FROM receipts WHERE decision_id=?',(decision_id,)).fetchone()
        if row is None:return None
        body=json.loads(row['body'])
        if content_hash(body)!=row['body_hash']:raise ValueError('Corrupt score receipt')
        return body

    def record(self,receipt,feedback):
        with self.db() as db:
            digest=content_hash(receipt);prior=db.execute('SELECT body_hash FROM receipts WHERE decision_id=?',(receipt['decision_id'],)).fetchone()
            if prior:
                if prior['body_hash']!=digest:raise ValueError('Immutable score conflict')
                return
            db.execute('INSERT INTO receipts VALUES (?,?,?,?,?,?)',(receipt['decision_id'],receipt['user_id'],receipt['episode_id'],receipt['scored_at_time_s'],canonical(receipt),digest))
            if feedback is not None:
                db.execute('INSERT INTO deliveries VALUES (?,?,?,?,?,?,NULL)',(feedback['feedback_id'],feedback['target_decision_id'],feedback['user_id'],feedback['arrived_at_time_s'],canonical(feedback),content_hash(feedback)))

    def due(self,user_id,now_s):
        with self.db() as db:rows=list(db.execute('SELECT body,body_hash FROM deliveries WHERE user_id=? AND arrived_at<=? AND result IS NULL ORDER BY arrived_at,feedback_id LIMIT 64',(user_id,now_s)))
        events=[]
        for row in rows:
            body=json.loads(row['body'])
            if content_hash(body)!=row['body_hash']:raise ValueError('Corrupt delayed feedback')
            events.append(body)
        return events

    def delivered(self,feedback_id,result):
        with self.db() as db:
            row=db.execute('SELECT result FROM deliveries WHERE feedback_id=?',(feedback_id,)).fetchone()
            if row is None:raise KeyError('Unknown feedback receipt')
            if row['result'] is None:db.execute('UPDATE deliveries SET result=? WHERE feedback_id=?',(canonical(result),feedback_id))

    def receipt_rows(self):
        db=sqlite3.connect('file:'+str(self.path)+'?mode=ro',uri=True)
        try:
            for row in db.execute('SELECT body,body_hash FROM receipts ORDER BY source_time,decision_id'):
                body=json.loads(row[0]);assert content_hash(body)==row[1];yield body
        finally:db.close()
