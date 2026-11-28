import json,sys,types,hashlib,socket
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
package=types.ModuleType('tests');package.__path__=[str(ROOT/'tests')];sys.modules['tests']=package
socket.socket.connect=lambda *a,**k: (_ for _ in ()).throw(AssertionError('offline only'))
from tests.preference_fixture import create,scene
from tests.test_remediation_snapshot_integration import pipeline
from tests.test_w5_reasoning_integration import inbox,observation
from responsivegpt.application.slow_tasks import execute_slow_task
from responsivegpt.domain.preference_state import content_hash
with TemporaryDirectory() as tmp:
 store,w=create(tmp);session,requests,_=pipeline(tmp,w);box=inbox(tmp,store);session.slow_tasks=box
 snap=w.snapshot('A',now_s=0,context_group_id='g')
 session.reactive.cache_namespace['protocol']='caller-A';a=session._context(snap)
 session.reactive.cache_namespace['protocol']='caller-B';b=session._context(snap)
 out=session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0',longitudinal_observation=observation())
 active=box.active('A');model=session.planning.chat_model;old=model.client.chat.completions.create
 model.client.chat.completions.create=Mock(side_effect=TimeoutError('controlled provider timeout'))
 status=box.execute(active['task_id'],lambda body:execute_slow_task(body,planning=session.planning,reasoner=None))
 model.client.chat.completions.create=old
 after=box.get(active['task_id'])
 result={'caller_contexts_equal':a==b,'caller_contexts':[a,b],'execute':status,'task_status':after['status'],
         'unknown_attempts':sum(row['response'] is None for row in model.request_ledger.rows()),
         'source':{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ('src/responsivegpt/application/preference_session.py','src/responsivegpt/application/slow_tasks.py')}}
 Path(sys.argv[1]).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
