"""Prove the extracted default wire hooks preserve the complete old AST."""
from pathlib import Path
import ast,copy,hashlib,json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(tree):return ast.dump(tree,include_attributes=False)
name='src/responsivegpt/infrastructure/llm_jiekou.py'
old=ast.parse((HERE/'before'/name).read_text());new=ast.parse((ROOT/name).read_text())
def cls(tree):return next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='JiekouChatModel')
def method(tree,name):return next(n for n in cls(tree).body if isinstance(n,ast.FunctionDef) and n.name==name)
before=method(old,'_complete');after=method(new,'_complete')
start=next(i for i,n in enumerate(before.body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='kwargs' for t in n.targets))
old_builder=before.body[start:start+2]
builder=method(new,'_request_kwargs').body
if isinstance(builder[0],ast.Expr) and isinstance(builder[0].value,ast.Constant) and isinstance(builder[0].value.value,str):builder=builder[1:]
assert dump(ast.Module(body=builder[:-1],type_ignores=[]))==dump(ast.Module(body=old_builder,type_ignores=[]))
assert ast.unparse(method(new,'_request_kwargs').body[-1])=='return kwargs'
old_send=next(n for n in ast.walk(before) if isinstance(n,ast.If) and ast.unparse(n.test)=="self.transport == 'anthropic_messages'")
class WireNames(ast.NodeTransformer):
    def visit_Name(self,node):
        return ast.Subscript(value=ast.Name(id='kwargs',ctx=ast.Load()),slice=ast.Constant(value={'model':'model','messages':'messages','limit':'max_completion_tokens'}[node.id]),ctx=ast.Load()) if node.id in ('model','messages','limit') else node
expected_if=copy.deepcopy(old_send);expected_if=WireNames().visit(expected_if)
expected=[ast.If(test=expected_if.test,body=[ast.Return(value=expected_if.body[0].value)],orelse=[]),ast.Return(value=expected_if.orelse[0].value)]
assert dump(ast.Module(body=method(new,'_send_request').body,type_ignores=[]))==dump(ast.Module(body=expected,type_ignores=[]))
class InlineHooks(ast.NodeTransformer):
    def visit_Assign(self,node):
        if isinstance(node.value,ast.Call):
            fn=ast.unparse(node.value.func)
            if fn=='self._request_kwargs':return copy.deepcopy(old_builder)
            if fn=='self._send_request':return copy.deepcopy(old_send)
        return self.generic_visit(node)
projected=InlineHooks().visit(copy.deepcopy(after));assert dump(projected)==dump(before)
newcls=cls(new)
newcls.body=[projected if isinstance(n,ast.FunctionDef) and n.name=='_complete' else n for n in newcls.body
    if not isinstance(n,ast.FunctionDef) or n.name not in ('_request_kwargs','_send_request')]
assert dump(new)==dump(old),'No other legacy module semantics may change'
class Offline(ast.NodeTransformer):
    def visit_If(self,node):
        if isinstance(node.test,ast.Name) and node.test.id=='cloud':return [self.visit(n) for n in node.orelse]
        return self.generic_visit(node)
    def visit_IfExp(self,node):
        if isinstance(node.test,ast.Name) and node.test.id=='cloud':return self.visit(node.orelse)
        return self.generic_visit(node)
components='src/responsivegpt/application/execution_components.py'
assert dump(Offline().visit(ast.parse((HERE/'before'/components).read_text())))==dump(Offline().visit(ast.parse((ROOT/components).read_text())))
result={'result':'PASS','default_chat_complete_full_AST_equal_after_verified_hook_inlining':True,
    'all_other_default_chat_module_AST_equal':True,'offline_components_AST_equal':True,
    'captured_before_sha256':{p:sha(HERE/'before'/p) for p in [name,components]},
    'current_sha256':{p:sha(ROOT/p) for p in [name,components]},
    'scope':'Base Jiekou and legacy GPT CloudChatModel use the verified default hooks. New ProfiledCloudChatModel deliberately overrides them only in the explicit authorized cloud branch; old resource/paid runs retain original identities.'}
(HERE/'default-path-proof.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print({'default_path_proof':'PASS'})
