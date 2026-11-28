"""Bridge actual fresh-run source to a strictly rejecting experimental resume guard."""
import ast,hashlib,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
old=json.loads((HERE/'offline-final/result.json').read_text())['source_sha256']
changed=[]
for name,want in old.items():
    captured=HERE/'captured-source-before-resume-guard'/name
    assert hashlib.sha256(captured.read_bytes()).hexdigest()==want
    if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=want:changed.append(name)
runtime='src/responsivegpt/application/g6_matched_controls_v2.py'
test='tests/test_g6_development_v2.py'
assert set(changed)=={runtime,test}
prior=ast.parse((HERE/'captured-source-before-resume-guard'/runtime).read_text())
current=ast.parse((ROOT/runtime).read_text())
cls=next(n for n in current.body if isinstance(n,ast.ClassDef) and n.name=='MatchedDevelopmentRunnerV2')
init=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='__init__')
guard=init.body.pop(0)
assert isinstance(guard,ast.If) and ast.dump(guard.test)=="Name(id='resume', ctx=Load())"
assert len(guard.body)==1 and isinstance(guard.body[0],ast.Raise) and not guard.orelse
assert ast.dump(current,include_attributes=False)==ast.dump(prior,include_attributes=False)
driver=ast.parse((ROOT/'scripts/run_g6_development_v2.py').read_text())
calls=[n for n in ast.walk(driver) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='MatchedDevelopmentRunnerV2']
assert len(calls)==1 and all(k.arg!='resume' for k in calls[0].keywords)
def tests(path):
    return {n.name for n in ast.walk(ast.parse(path.read_text())) if isinstance(n,ast.FunctionDef) and n.name.startswith('test_')}
previous=tests(HERE/'captured-source-before-resume-guard'/test);now=tests(ROOT/test)
assert previous<now and len(now-previous)==1
old_test_tree=ast.parse((HERE/'captured-source-before-resume-guard'/test).read_text())
new_test_tree=ast.parse((ROOT/test).read_text())
for node in new_test_tree.body:
    if isinstance(node,ast.ClassDef):
        node.body=[n for n in node.body if not isinstance(n,ast.FunctionDef) or n.name not in now-previous]
assert ast.dump(old_test_tree,include_attributes=False)==ast.dump(new_test_tree,include_attributes=False)
result=dict(result='PASS_IDENTITY_BRIDGE_FOR_FRESH_RUNS_ONLY',actual_20_run_source='captured-source-before-resume-guard',
    actual_20_run_source_files=len(old),actual_collection_regression_tests=571,current_expected_tests=572,
    changed_files=changed,only_runtime_change='early PermissionError for resume=True before any run handle opens',
    fresh_execution_AST_identical_after_removing_rejecting_guard=True,
    all_20_driver_calls_use_default_resume_false=True,old_test_methods_retained=len(previous),new_test_methods=len(now-previous),
    all_previous_test_and_helper_AST_unchanged=True,production_and_v1_source_unchanged=True,
    scope='No claim of experimental candidate replay recovery. Preserve old run/source IDs; do not relabel raw data as newly collected source.')
(HERE/'resume-boundary-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(result)
