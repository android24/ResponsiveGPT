"""Prove late W5-only identity/timeout checks touches no executable dependency of G2 replay."""
import ast
import hashlib
from importlib.util import resolve_name
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
captured_root=Path('/private/tmp/responsivegpt_w5_replay_resources_v1_20261107')
captured=json.loads((captured_root/'validation-manifest.json').read_text())['source_sha256']
current=json.loads((HERE/'final/result.json').read_text())['source_sha256']
changed=sorted(name for name,value in captured.items() if current.get(name)!=value)
added=sorted(set(current)-set(captured))
assert changed==['src/responsivegpt/application/preference_session.py','src/responsivegpt/application/slow_tasks.py','tests/test_w5_reasoning_integration.py']
assert added==[]
modules={};names={}
for path in captured:
    bits=list(Path(path).with_suffix('').parts)
    if bits[0]=='src':bits=bits[1:]
    if bits[-1]=='__init__':bits=bits[:-1]
    name='.'.join(bits);modules[name]=path;names[path]=name
roots=['scripts.validate_runner_resources','tests.remediation_runtime_worker','tests.remediation_runtime_fixture']
seen=set();queue=roots[:]
while queue:
    name=queue.pop()
    if name in seen or name not in modules:continue
    seen.add(name);path=modules[name]
    for i in range(1,len(name.split('.'))):
        parent='.'.join(name.split('.')[:i])
        if parent in modules:queue.append(parent)
    package=name if Path(path).name=='__init__.py' else name.rpartition('.')[0]
    source=HERE/'resource_source_v1'/path
    assert hashlib.sha256(source.read_bytes()).hexdigest()==captured[path]
    for node in ast.walk(ast.parse(source.read_text())):
        if isinstance(node,ast.Import):queue.extend(alias.name for alias in node.names)
        elif isinstance(node,ast.ImportFrom):
            base=resolve_name('.'*node.level+(node.module or ''),package) if node.level else node.module or ''
            queue.append(base);queue.extend(base+'.'+alias.name for alias in node.names if alias.name!='*')
dependencies={modules[name]:captured[modules[name]] for name in sorted(seen)}
assert not set(changed)&set(dependencies)
for name,want in dependencies.items():
    assert current[name]==want and hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==want,name
result={'result':'PASS','command':['verify_g2_dependency_scope.py'],'roots':roots,
        'static_transitive_imports_including_function_local_imports':dependencies,
        'late_changed_W5_only_files':changed,'late_added_test_only':added,
        'captured_full_source_sha256':captured,'current_full_source_sha256':current,
        'scope':'The completed G2 replay/recovery run used its exact captured source before late W5-only identity and timeout handling. Its executable dependency closure is byte-identical to final source; late changes are not imported by that runner. The generic source-digest scanner reads all files as identity data, so its opaque digest changes and the older completed run must not be resumed under new code. No old run/result is relabeled as the final W5 implementation. Final498 tests and repeated W5 typed stress validate the changed session/slow-task modules.'}
(HERE/'G2-dependency-scope.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'result':'PASS','unchanged_G2_executable_files':len(dependencies),'changed_W5_only_files':len(changed),'new_test_files':len(added)}))
