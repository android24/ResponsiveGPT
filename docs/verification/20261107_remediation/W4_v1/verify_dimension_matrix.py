"""Independent W0 parameter reference for all three signed application updates."""
import hashlib
import json
from pathlib import Path
import sys
import types
import socket

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
package=types.ModuleType('tests');package.__path__=[str(ROOT/'tests')];sys.modules['tests']=package
def deny(*a,**kw):raise AssertionError('Dimension matrix forbids real network')
socket.socket.connect=deny;socket.create_connection=deny
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.application.preference_session import transparent_proposer
from tests.test_remediation_snapshot_integration import pipeline
from tests.preference_fixture import scene,event

final=json.loads((HERE/'final7/result.json').read_text())
for name,want in final['source_sha256'].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==want
params_path=ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/parameters.json'
params=json.loads(params_path.read_text())['preferences']
results=[]
for dimension,param in params.items():
 for direction in (-1,1):
  root=HERE/'dimension_matrix_final'/(dimension+'_'+str(direction));root.mkdir(parents=True,exist_ok=False)
  store=StateStore(root/'preferences.sqlite',run_id='dimension-final:'+dimension+':'+str(direction),create=True)
  writer=PreferenceCommitter(store);writer.initialize('A');writer.initialize('B');before_B=store.load('B').to_dict()
  session,requests,retriever=pipeline(root,writer)
  initial=session.decide(scene(),user_id='A',context_group_id='public_constant_gap40',decision_id='d0')
  feedback=event(dimension=dimension,direction=direction,observed=.8,arrived=1)
  applied=session.submit_feedback('A',feedback,now_s=1,proposer=transparent_proposer)
  final_decision=session.decide(scene(10),user_id='A',context_group_id='public_constant_gap40',decision_id='d1')
  expected={key:value['initial'] for key,value in params.items()}
  expected[dimension]=param['initial']+direction*param['step']
  assert final_decision['snapshot']['values']==expected
  assert final_decision['snapshot']['profile_version']==1
  assert store.load('B').to_dict()==before_B
  assert all(row['snapshot']==final_decision['snapshot'] for row in requests[-2:])
  query=retriever.retrieve_docs_for_rag.call_args.kwargs['query_text']
  assert final_decision['snapshot']['effective_hash'] in query
  record={'dimension':dimension,'unit':param['unit'],'direction':direction,'expected':expected,
          'actual_snapshot':final_decision['snapshot'],'original_decision':initial,'final_decision':final_decision,
          'feedback':feedback,'commit':applied,'requests':requests,'retrieval_query':query,'B_unchanged':True}
  (root/'result.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
  results.append({'dimension':dimension,'unit':param['unit'],'direction':direction,'before':param['initial'],
                  'after':expected[dimension],'profile_version':1,'all_actual_consumer_snapshots_match':True})
(HERE/'dimension-matrix-final.json').write_text(json.dumps({'result':'PASS','command':sys.argv,'cases':results,
 'parameters_sha256':hashlib.sha256(params_path.read_bytes()).hexdigest(),'source_sha256':final['source_sha256'],
 'real_network_calls':0,'scope':'Three coordinate directions, units, bounded steps and real prompt/query visibility; deterministic provider, no executed-behavior or scientific benefit claim.'},ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'result':'PASS','dimensions':3,'signed_cases':6,'real_network_calls':0}))
