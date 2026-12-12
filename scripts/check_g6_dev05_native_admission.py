"""Fixed, read-only DEV-05 admission diff. Exit 2 = HOLD; no execution mode."""
import ast
from collections import Counter
from importlib.util import resolve_name
import inspect
import json
import os
from pathlib import Path
import sys
from textwrap import dedent

from responsivegpt.application import g6_cloud_runtime as runtime
from responsivegpt.interface import g6_cloud_development as entry
from scripts import g6_dev05_offline_binding as spec
from scripts.audit_g6_dev04_criteria import require


review = spec.review
native = review.native
READINESS = ("docs/verification/20261206_g6_dev05_ten_slot_readiness_v1/bindings.json",
             "3afedbf0c486af7423cfc0a50b0794fbe9278bf1111d9662ad465fe2d2967332")
FIXTURE_SHA = "16f990abbfb5917c49aff85ae7fc6ad097a629e245597d01fa6d3a2d492a6f68"


def guard(event, args):
    review.guard(event, args)
    if event in {"sqlite3.connect", "os.system", "os.posix_spawn", "os.fork", "os.exec", "os.mkdir",
                 "os.remove", "os.rmdir", "os.rename", "os.link", "os.symlink", "os.truncate"}:
        raise PermissionError("side effect forbidden in read-only admission audit")
    if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        p = Path(os.fsdecode(args[0])).resolve()
        review.guard(event, (str(p), *args[1:]))
        public_source = p.is_relative_to(review.ROOT / "src/responsivegpt/evaluation") and p.suffix == ".py"
        if ("owner" in p.parts or ("evaluation" in p.parts and not public_source)
                or p.name in {"evaluation-inputs.json", "hidden-targets.json"}
                or args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            raise PermissionError("private or writable path forbidden in read-only admission audit")


def one(nodes):
    items = list(nodes)
    require(len(items) == 1, "ambiguous or missing native selection statement")
    return items[0]


def nodes(function, kind):
    tree = ast.parse(dedent(inspect.getsource(function)))
    return [n for n in ast.walk(tree) if isinstance(n, kind)]


def scope_value(expr, scope):
    """Interpret only the pinned native scope predicates, never execute their functions."""
    name = ast.unparse(expr)
    if name == "plan['scope']":
        return scope
    if name == "plan['admission']['dispatch_status']":
        return None  # offline design has no dispatch clearance
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name) and expr.id.endswith("_SCOPE"):
        return getattr(native, expr.id)
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        aliases = dict(candidate=review.writer, presend=native.presend, technical=native.technical,
                       second=native.second, supplement=native.supplement)
        if expr.value.id in aliases and expr.attr in {"SCOPE", "DISPATCH"}:
            return getattr(aliases[expr.value.id], expr.attr)
    if isinstance(expr, (ast.Set, ast.Tuple)):
        return tuple(scope_value(x, scope) for x in expr.elts)
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
        a, b = scope_value(expr.left, scope), scope_value(expr.comparators[0], scope)
        if isinstance(expr.ops[0], ast.Eq):
            return a == b
        if isinstance(expr.ops[0], ast.In):
            return a in b
        if isinstance(expr.ops[0], ast.NotIn):
            return a not in b
    if isinstance(expr, ast.BoolOp):
        values = [scope_value(v, scope) for v in expr.values]
        return all(values) if isinstance(expr.op, ast.And) else any(values)
    raise ValueError("unreviewed scope predicate: " + name)


def assigned(statements, target):
    return one(n.value for n in statements if isinstance(n, ast.Assign)
               and any(ast.unparse(t) == target for t in n.targets))


def selected_symbol(caller, expr):
    require(isinstance(expr, ast.Name), "unreviewed native factory reference")
    module = inspect.getmodule(caller)
    local = [(imp, a) for imp in nodes(caller, ast.ImportFrom) for a in imp.names
             if (a.asname or a.name) == expr.id]
    if local:
        imp, alias = one(local)
        return resolve_name("." * imp.level + imp.module, module.__package__) + "." + alias.name
    return spec.symbol(getattr(module, expr.id))


def native_route(scope):
    """Read the branch expressions in the pinned native entry. No plan, role or worker is created."""
    f = entry.execute_slot
    runner = one(n for n in nodes(f, ast.If) if any(isinstance(s, ast.Assign) and
                 ast.unparse(s.targets[0]) == "runner" for s in n.body))
    selected = assigned(runner.body if scope_value(runner.test, scope) else runner.orelse, "runner")
    model = runtime.model_components
    root_try = one(nodes(model, ast.Try))
    switch = one(n for n in root_try.body if isinstance(n, ast.If) and any(isinstance(s, ast.Assign) and
                 ast.unparse(s.targets[0]) == "model_type" for s in n.body))
    chat = assigned(switch.body if scope_value(switch.test, scope) else root_try.body, "model_type")
    roles = {}
    for caller in (runtime.build_session, runtime.G6SlowProcess.entry):
        call = one(n for n in nodes(caller, ast.Call) if ast.unparse(n.func) == "model_components")
        role = ast.literal_eval(one(k.value for k in call.keywords if k.arg == "role"))
        require(role not in roles, "duplicate native role")
        roles[role] = selected_symbol(model, chat)
    require(set(roles) == {"fast", "slow"}, "incomplete native role selection")
    deny = one(n for n in nodes(native.validate_plan, ast.Compare)
               if ast.unparse(n.left) == "plan['scope']" and isinstance(n.ops[0], ast.NotIn))
    technical = one(n for n in nodes(f, ast.If) if any(isinstance(c, ast.Call) and
                    ast.unparse(c.func) == "technical.slot_acceptance" for s in n.body for c in ast.walk(s)))
    frozen = one(k.value for k in nodes(f, ast.keyword) if k.arg == "frozen_evaluation")
    budget = assigned(nodes(native.RequestGuard.__init__, ast.Assign), "self.r4_dispatch_budget")
    spend_hook = one(n for n in nodes(native.RequestGuard.__call__, ast.If)
                     if ast.unparse(n.test) == "self.r4_dispatch_budget")
    require(any(isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and
                ast.unparse(s.value.func) == "second.check_reserved_spend" for s in spend_hook.body),
            "reservation check absent from native hook")
    return dict(scope_listed=not scope_value(deny, scope), runner=selected_symbol(f, selected.func),
                fast_transport=roles["fast"], slow_transport=roles["slow"],
                slot_technical_gate=scope_value(technical.test, scope),
                native_frozen_summary=selected_symbol(f, frozen.func),
                reserved_spend_guard=scope_value(budget, scope))


def writer_arm():
    gate = one(n for n in nodes(spec.WindowCloudDevelopmentRunner.__init__, ast.If)
               if any(isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and
                      ast.unparse(s.value.func) == "candidate.install" for s in n.body))
    cond = gate.test
    require(isinstance(cond, ast.Compare) and len(cond.ops) == 1 and isinstance(cond.ops[0], ast.Eq)
            and ast.unparse(cond.left) == "self.arm", "unreviewed R4 writer selection")
    return ast.literal_eval(cond.comparators[0])


def verify_positions(rows, resolver, units, policy):
    require([(r["unit"], r["arm"]) for r in rows] == list(resolver.keys()), "foreign or reordered positions")
    for i, r in enumerate(rows, 1):
        b = resolver.resolve(r["unit"], r["arm"])
        require(set(r) == {"position","arm","unit","arm_policy_sha256","public_input_sha256"},
                "undeclared position fields")
        require(type(r["position"]) is int and r["position"] == i and r["public_input_sha256"] == b.public_hash ==
                review.prepared.identity(units[b.unit][0]), "public input or ordinal drift")
        require(r["arm_policy_sha256"] == review.prepared.identity(policy[b.arm]), "arm policy drift")


def differences(expected, observed):
    require(expected.keys() == observed.keys(), "unreviewed or missing comparison field")
    return [k for k in expected if expected[k] != observed[k] or type(expected[k]) is not type(observed[k])]


def report():
    resolver = spec.Resolver()  # pins native source inventory, method, scorer and transport
    design = review.load(*review.INPUTS["design"])
    readiness = review.load(*READINESS)
    fixture = review.load(review.FIXTURE / "development-plan.json", FIXTURE_SHA)
    templates = {s["arm"]: s["public_execution"] for s in fixture["slots"]}
    units = review.sealed_units()
    rows = readiness["positions"]
    fairness = review.load(*review.INPUTS["fairness"])
    verify_positions(rows, resolver, units, {p["arm"]: p for p in fairness["arms"]})
    scope = design["scope"]
    require(not design["dispatchable"] and design["proposed_monetary_cap_usd"] is None
            and design["authorized_requests"] == design["authorized_spend_usd"] == 0,
            "not the reviewed offline decision")
    route = native_route(scope)
    reference = review.load(*review.INPUTS["model_reference"])["binding"]
    method, transport = review.writer.method_contract(), native.technical.identity(review.ROOT)
    caps = design["limits_not_permission"]["per_slot"]
    writer_selector = writer_arm()
    results, counts = [], Counter()
    for row in rows:
        uid, arm = row["unit"], row["arm"]
        b = resolver.resolve(uid, arm)
        public = units[uid][0]
        inputs = dict(templates[arm], users=["audit-placeholder"], initial=public["adaptation_initial"],
                      programs=public["programs"])
        cfg = native.normalize_config(inputs, binding=reference, plan_path="NO_PLAN", plan_sha256="NOT_A_HASH",
                authorization_path="NO_AUTH", authorization_sha256="NOT_A_HASH", slot_id=uid+"__"+arm)
        actual = cfg["g6_binding"]
        expected = dict(scope_listed=True, runner=b.runner, fast_transport=b.fast.constructor,
                        slow_transport=b.slow.constructor, slot_technical_gate=True,
                        native_frozen_summary=b.scorer, reserved_spend_guard=True,
                        study_identity=True, transport_identity=True, pilot_usd_cap_bound=True,
                        dedicated_r4_writer=spec.symbol(review.writer.install) in b.hooks,
                        mode=b.mode, rule=b.rule, attempts=caps["attempts"], ledger_tokens=caps["budget_tokens"],
                        wall_s=caps["wall_s"])
        observed = dict(route, study_identity=actual.get("study_method") == method,
                        transport_identity=actual.get("presend") == transport,
                        pilot_usd_cap_bound=design["proposed_monetary_cap_usd"] is not None,
                        dedicated_r4_writer=(route["runner"] == spec.symbol(spec.WindowCloudDevelopmentRunner)
                                             and arm == writer_selector),
                        mode=cfg["reasoning_mode"], rule=cfg["update_rule"],
                        attempts=cfg["run_limits"]["max_attempts"], ledger_tokens=cfg["run_limits"]["max_tokens"],
                        wall_s=actual["binding"]["max_wall_time_s"])
        missing = differences(expected, observed)
        counts.update(missing)
        results.append(dict(position=row["position"], unit=uid, arm=arm, public_sha256=b.public_hash,
                            binding_sha256=b.fingerprint, expected=expected, observed=observed, gaps=missing))
    return dict(schema="dev05_readonly_native_admission_diff_v1", decision="HOLD_NO_DISPATCH",
                dispatchable=False, design_scope=scope, native_source_inventory=spec.SOURCE,
                scope_projection_only=True, gap_counts=dict(counts), positions=results,
                model_calls=0, research_slots=0, new_qualified_pairs=0, formal_N=None)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Read-only admission diff takes no arguments.")
    sys.addaudithook(guard)
    print(json.dumps(report(), indent=2, sort_keys=True, allow_nan=False))
    raise SystemExit(2)  # producing a valid diagnostic never grants admission
