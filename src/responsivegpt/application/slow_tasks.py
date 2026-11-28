"""Durable split-phase slow work. No model/SQLite client is shared across workers.

Enqueue/observe/collect never perform network IO. A separately owned worker calls
execute() with its own model + request-ledger connection. Dispatched-but-unknown
work cannot be automatically reclaimed or resent. Source time determines expiry;
wall latency is recorded by the existing request ledger, not used as simulation time.
"""
from contextlib import contextmanager
from pathlib import Path
import json
import sqlite3
from ..domain.preference_state import canonical, content_hash, number, identifier
from ..infrastructure.atomic_io import atomic_json

VERSION = 'slow_inbox_v1'
ACTIVE = ('queued','dispatched','responded','unresolved')


def stable_snapshot(snapshot):
    return {k:v for k,v in snapshot.items() if k not in ('source_time_s','effective_hash','snapshot_id')}


class SlowTaskStore:
    def __init__(self, path, *, run_id, method_identity, create=False):
        self.path=Path(path).resolve()
        self.owner={'schema':VERSION,'run_id':run_id,'method_identity':method_identity}
        if not identifier(run_id) or not method_identity:
            raise ValueError('Explicit run/method identity required')
        owner_path=self.path.with_suffix(self.path.suffix+'.owner.json')
        if create:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.path.open('xb'):
                pass
            with sqlite3.connect(self.path) as db:
                db.executescript('''CREATE TABLE owner(body TEXT NOT NULL);
                    CREATE TABLE clocks(user_id TEXT PRIMARY KEY, body TEXT NOT NULL);
                    CREATE TABLE tasks(task_id TEXT PRIMARY KEY,user_id TEXT NOT NULL,kind TEXT NOT NULL,
                        status TEXT NOT NULL,body TEXT NOT NULL,body_hash TEXT NOT NULL,response TEXT,response_hash TEXT,result TEXT);
                    CREATE UNIQUE INDEX active_user ON tasks(user_id) WHERE status IN ('queued','dispatched','responded','unresolved');''')
                db.execute('INSERT INTO owner VALUES (?)',(canonical(self.owner),))
            atomic_json(owner_path,self.owner)
        if not self.path.is_file() or json.loads(owner_path.read_text()) != self.owner:
            raise ValueError('Slow inbox owner mismatch; no recovery/write permitted')
        with self.transaction() as db:
            if json.loads(db.execute('SELECT body FROM owner').fetchone()[0]) != self.owner:
                raise ValueError('Slow inbox internal owner mismatch')

    @contextmanager
    def transaction(self):
        db=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        db.row_factory=sqlite3.Row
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

    def observe(self, snapshot):
        body=snapshot.to_dict()
        with self.transaction() as db:
            row=db.execute('SELECT body FROM clocks WHERE user_id=?',(snapshot.user_id,)).fetchone()
            if row and json.loads(row['body'])['source_time_s'] > snapshot.source_time_s:
                raise ValueError('Nonmonotonic slow source clock')
            db.execute('INSERT OR REPLACE INTO clocks VALUES (?,?)',(snapshot.user_id,canonical(body)))

    def enqueue(self, *, task_id, kind, snapshot, payload, cache_context):
        if kind not in ('risk_planning','preference') or not identifier(task_id):
            raise ValueError('Invalid slow task identity/kind')
        if (cache_context.get('user_id') != snapshot.user_id
                or cache_context.get('effective_snapshot_hash') != snapshot.effective_hash):
            raise ValueError('Slow input/cache identity mismatch')
        body=dict(task_id=task_id,kind=kind,snapshot=snapshot.to_dict(),payload=payload,cache_context=cache_context,
                  expires_at_time_s=snapshot.source_time_s+2.)
        digest=content_hash(body)
        with self.transaction() as db:
            prior=db.execute('SELECT * FROM tasks WHERE task_id=?',(task_id,)).fetchone()
            if prior:
                if prior['body_hash'] != digest:
                    raise ValueError('Slow task ID/content conflict')
                return dict(prior)
            pending=db.execute("SELECT task_id,status FROM tasks WHERE user_id=? AND status IN ('queued','dispatched','responded','unresolved')",(snapshot.user_id,)).fetchone()
            if pending:
                return {'status':'busy','task_id':pending['task_id']}
            db.execute('INSERT INTO tasks VALUES (?,?,?,?,?,?,NULL,NULL,NULL)',
                       (task_id,snapshot.user_id,kind,'queued',canonical(body),digest))
            return {'status':'queued','task_id':task_id}

    @staticmethod
    def _fresh(body, current):
        return (current is not None and body['snapshot']['source_time_s'] <= current['source_time_s'] < body['expires_at_time_s']
                and stable_snapshot(body['snapshot']) == stable_snapshot(current))

    def execute(self, task_id, worker, *, fault=None):
        """worker receives a copy and has NO preference writer capability.

        This function can block on IO, so call it in a separate worker/process.
        It is never called by PreferenceSession.decide/submit_queued_feedback.
        """
        fault=fault or (lambda stage:None)
        with self.transaction() as db:
            row=db.execute('SELECT * FROM tasks WHERE task_id=?',(task_id,)).fetchone()
            if row is None:
                raise KeyError('Unknown slow task')
            if row['status'] != 'queued':
                return {'status':row['status'],'reason':'not_redispatched'}
            body=json.loads(row['body'])
            if content_hash(body) != row['body_hash']:
                raise ValueError('Slow task body hash mismatch')
            clock=db.execute('SELECT body FROM clocks WHERE user_id=?',(row['user_id'],)).fetchone()
            if not self._fresh(body,json.loads(clock['body']) if clock else None):
                db.execute("UPDATE tasks SET status='stale',result=? WHERE task_id=?",(canonical({'status':'stale','reason':'invalid_before_dispatch'}),task_id))
                return {'status':'stale'}
            db.execute("UPDATE tasks SET status='dispatched' WHERE task_id=?",(task_id,))
        fault('after_dispatch_record')
        try:
            response=worker(body)
            response_bytes=canonical(response)
        except Exception as exc:
            # Includes budget/transport/parse errors. No free retry is inferred.
            with self.transaction() as db:
                db.execute("UPDATE tasks SET status='unresolved',result=? WHERE task_id=?",(canonical({'status':'failed','error_type':type(exc).__name__,'reason':str(exc),'automatic_redispatch':False}),task_id))
            return {'status':'failed','error_type':type(exc).__name__}
        fault('before_response_record')
        with self.transaction() as db:
            db.execute("UPDATE tasks SET status='responded',response=?,response_hash=? WHERE task_id=?",(response_bytes,content_hash(response),task_id))
        fault('after_response_record')
        return {'status':'responded'}

    def collect(self, task_id, committer, *, fault=None, cache_context=None):
        """The application writer checks identity/TTL again under inbox lock.

        Source-clock advances serialize with this transaction. Preference CAS,
        feedback TTL and eligibility are independently rechecked in the committer.
        A crash after preference commit replays its durable proposal receipt.
        """
        from .preference_reasoning import commit_output
        from .planning_schema import validate_planning_output
        fault=fault or (lambda stage:None)
        if committer.store.run_id != self.owner['run_id']:
            raise ValueError('Slow task/committer run mismatch')
        with self.transaction() as db:
            row=db.execute('SELECT * FROM tasks WHERE task_id=?',(task_id,)).fetchone()
            if row is None:
                raise KeyError('Unknown slow task')
            if row['result'] is not None:
                return json.loads(row['result'])
            if row['status'] != 'responded':
                return {'status':row['status'],'reason':'no_durable_response'}
            body=json.loads(row['body'])
            if content_hash(body) != row['body_hash']:
                raise ValueError('Slow input modified')
            clock=db.execute('SELECT body FROM clocks WHERE user_id=?',(row['user_id'],)).fetchone()
            current=json.loads(clock['body']) if clock else None
            response=json.loads(row['response'])
            if content_hash(response) != row['response_hash']:
                result={'status':'invalid_response','reason':'durable_response_hash_mismatch'}
                db.execute("UPDATE tasks SET status='invalid',result=? WHERE task_id=?",(canonical(result),task_id))
                return result
            # Recover an already completed atomic commit even if source time or
            # state has since advanced. Its immutable task response must match.
            prior=None
            if row['kind']=='preference':
                from .preference_reasoning import validate_output
                try:
                    proposal=validate_output(body['payload'],response)
                    with committer.store.connection() as state_db:
                        prior=state_db.execute('SELECT body_hash,result FROM proposals WHERE user_id=? AND proposal_id=?',
                            (row['user_id'],proposal['proposal_id'])).fetchone()
                    if prior and prior['body_hash'] != content_hash(proposal):
                        raise ValueError('Preference receipt conflict')
                except (ValueError,TypeError,KeyError) as exc:
                    result={'status':'invalid_response','reason':str(exc)}
                    db.execute("UPDATE tasks SET status='invalid',result=? WHERE task_id=?",(canonical(result),task_id))
                    return result
            if prior:
                result={**json.loads(prior['result']),'replayed':True}
            elif (not self._fresh(body,current) or cache_context is not None and
                  {k:v for k,v in cache_context.items() if k!='effective_snapshot_hash'} !=
                  {k:v for k,v in body['cache_context'].items() if k!='effective_snapshot_hash'}):
                result={'status':'stale','reason':'wrong_snapshot_or_expired_slow_output'}
            else:
                now=current['source_time_s']
                fresh=committer.snapshot(row['user_id'],now_s=now,context_group_id=current['context_group_id'])
                if stable_snapshot(fresh.to_dict()) != stable_snapshot(current):
                    result={'status':'stale','reason':'state_changed_during_processing'}
                elif row['kind']=='preference':
                    try:
                        result=commit_output(committer,body['payload'],response,now_s=now)
                    except (ValueError,TypeError,KeyError) as exc:
                        result={'status':'invalid_response','reason':str(exc)}
                else:
                    try:
                        planning=validate_planning_output(response)
                        if planning.get('diagnostics',{}).get('response_status') == 'invalid_response':
                            raise ValueError('Invalid risk planning response')
                        result={'status':'planning_ready','planning':planning,'origin_snapshot_hash':body['snapshot']['effective_hash'],
                                'expires_at_time_s':body['expires_at_time_s'],'source_time_s':body['snapshot']['source_time_s']}
                    except (ValueError,TypeError,KeyError) as exc:
                        result={'status':'invalid_response','reason':str(exc)}
            fault('after_business_commit')
            db.execute("UPDATE tasks SET status='collected',result=? WHERE task_id=?",(canonical(result),task_id))
            return result

    def get(self, task_id):
        with self.transaction() as db:
            row=db.execute('SELECT * FROM tasks WHERE task_id=?',(task_id,)).fetchone()
            return dict(row) if row else None

    def active(self, user_id):
        with self.transaction() as db:
            row=db.execute("SELECT * FROM tasks WHERE user_id=? AND status IN ('queued','dispatched','responded','unresolved')",(user_id,)).fetchone()
            return dict(row) if row else None

    def reconcile_response(self,task_id,ledger):
        """Local-only reconstruction after provider journaling, before task journaling.

        Unknown external attempts are never resent. A never-dispatched request
        can be explicitly resumed through its original attempt and dispatch CAS.
        """
        from .preference_reasoning import validate_output
        from .planning_schema import validate_planning_output
        from ..domain.logic import coerce_json
        row=self.get(task_id)
        if row is None:raise KeyError('Unknown slow task')
        if row['status'] not in ('dispatched','unresolved'):return {'status':row['status']}
        body=json.loads(row['body'])
        if content_hash(body)!=row['body_hash']:raise ValueError('Corrupt slow input')
        scope=dict(slow_task_id=task_id,kind=body['kind'],user_id=row['user_id'])
        context='planning' if body['kind']=='risk_planning' else 'preference'
        attempts=ledger.scoped_attempts(scope,context=context)
        if not attempts:
            # No HTTP can precede an owned ledger attempt. The executor calls
            # this only after the previous worker is gone and while run-locked.
            with self.transaction() as db:
                db.execute("UPDATE tasks SET status='queued',result=NULL WHERE task_id=? AND status IN ('dispatched','unresolved')",(task_id,))
            return {'status':'queued','reason':'no_external_attempt_ever_prepared'}
        if len(attempts)!=1:raise ValueError('Ambiguous slow request scope')
        attempt=attempts[0]
        if attempt['response'] is None:
            if attempt['state']=='prepared':
                ledger.authorize_unsent_resume(attempt['attempt_id'])
                with self.transaction() as db:db.execute("UPDATE tasks SET status='queued',result=NULL WHERE task_id=?",(task_id,))
                return {'status':'queued','reason':'durable_never_dispatched_attempt'}
            return {'status':'unresolved','reason':'no_provider_response_no_redispatch'}
        raw=ledger.response_object(attempt['attempt_id'])
        try:
            if raw.get('protocol_error'):raise ValueError('Invalid provider protocol')
            response=coerce_json(raw['provider_response']['choices'][0]['message']['content'])
            if body['kind']=='preference':validate_output(body['payload'],response)
            else:validate_planning_output(response)
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            ledger.mark(attempt['attempt_id'],'invalid_response',{'recovered':True,'reason':type(exc).__name__})
            with self.transaction() as db:db.execute("UPDATE tasks SET status='invalid',result=? WHERE task_id=?",(canonical({'status':'invalid_response','reason':str(exc)}),task_id))
            return {'status':'invalid_response'}
        ledger.mark(attempt['attempt_id'],'parsed',{'recovered_locally':True})
        with self.transaction() as db:db.execute("UPDATE tasks SET status='responded',response=?,response_hash=?,result=NULL WHERE task_id=?",(canonical(response),content_hash(response),task_id))
        return {'status':'responded','replayed_provider_response':True}


def execute_slow_task(body, *, planning, reasoner):
    """Worker adapter. Instantiate its transports/ledger inside that worker."""
    from .effective_snapshot import EffectiveSnapshot
    snapshot=EffectiveSnapshot.from_dict(body['snapshot'])
    model=planning.chat_model if body['kind']=='risk_planning' else reasoner.model
    scope=getattr(model,'set_request_scope',None)
    if callable(scope):
        scope(slow_task_id=body['task_id'],kind=body['kind'],user_id=snapshot.user_id)
    if body['kind']=='preference':
        return reasoner.run(body['payload'],cache_context=body['cache_context'])
    usage=getattr(model,'usage_context',None)
    from contextlib import nullcontext
    with usage('planning') if callable(usage) else nullcontext():
        output=planning.plan(**body['payload'],cache_context=body['cache_context'],effective_snapshot=snapshot)
    from ..infrastructure.llm_jiekou import LLMBudgetExceeded
    from ..infrastructure.request_ledger import ReservationExceeded,RequestUnresolved
    if isinstance(getattr(planning,'last_error',None),(LLMBudgetExceeded,ReservationExceeded,RequestUnresolved)):
        raise planning.last_error
    # PlanningService retains a fallback for historical replay. A transport
    # timeout with no durable response must still block automatic slow retries.
    ledger=getattr(model,'request_ledger',None)
    attempt=getattr(model,'last_attempt_id',None)
    if ledger is not None and attempt is not None:
        row=ledger.db.execute('SELECT response FROM attempts WHERE attempt_id=?',(attempt,)).fetchone()
        if row is not None and row['response'] is None:
            from ..infrastructure.request_ledger import RequestUnresolved
            raise RequestUnresolved('Risk planner has an unreconciled provider attempt')
    return output
