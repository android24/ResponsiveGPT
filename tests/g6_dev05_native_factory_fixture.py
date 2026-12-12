"""Offline-only probe of native build_session and the in-process slow worker entry."""
from contextlib import ExitStack
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from responsivegpt.application import g6_cloud_runtime as rt, g6_presend_plan as fixture
from scripts import g6_dev05_offline_binding as bindings, g6_presend_transport as transport
from scripts.audit_g6_dev04_criteria import require


review = bindings.review
CONFIG = "docs/verification/20261205_g6_dev03_qualified_report_v2/review.json"
CONFIG_SHA = "d56c2b498f95a6b5c2f41e5c0180260401fbb88a9f0da6064984fb8e2ddb7259"
FIXTURE_SHA = "16f990abbfb5917c49aff85ae7fc6ad097a629e245597d01fa6d3a2d492a6f68"
FAKE_URL = "https://fixture.invalid"


def guard(event,args):
    review.guard(event,args)
    if event == "open" and str(args[0]).endswith("/owner/hidden-targets.json"):
        raise PermissionError("prospective evaluator is not accessible in this fixture")


def inputs():
    plan = review.load(review.FIXTURE/"development-plan.json",FIXTURE_SHA)
    require(plan["scope"] == fixture.SCOPE and plan["binding"]["embedding_model"] == "fixture-embed",
            "not the disclosed mechanical fixture")
    return plan, {s["arm"]:s for s in plan["slots"]}


def projection(binding, template):
    """Only the model declarations needed by the factory; never synthesize a plan."""
    require(binding.fast.chat_model == binding.slow.chat_model and
            binding.fast.max_completion_tokens == binding.slow.max_completion_tokens,
            "native shared model declaration cannot express different role settings")
    return dict(chat_model=binding.fast.chat_model,max_completion_tokens=binding.fast.max_completion_tokens,
                embedding_model=binding.embedding_model,embedding_digest=binding.embedding_digest,
                timeout_s=template["timeout_s"])


def capture(root, slot, declared, scope, binding):
    """Drive native parent/worker callers. Never construct the SDK, Ollama client or a child process."""
    public = deepcopy(slot["public_execution"])
    require(set(public) == {"feedback_program","initial","max_frames","programs","protocol","reasoning_mode",
                            "run_limits","update_rule","users"} and public["reasoning_mode"] == binding.mode
            and public["update_rule"] == binding.rule, "disclosed mechanical arm mismatch")
    cfg = dict(run_limits=public["run_limits"],reasoning_mode=public["reasoning_mode"],
               g6_binding={"binding":declared})
    owned = SimpleNamespace(run_id="probe:"+binding.fingerprint,identity_hash=binding.fingerprint)
    calls, embed, peers = {}, {}, []
    ledgers = []
    def guard_ctor(path, config, *, role, fault):
        require(path == root and config is cfg and role not in calls, "unexpected role/owner")
        calls[role] = {}
        return role
    def ledger_ctor(path, *, run_id, identity_hash, run_limits, fault):
        require((path,run_id,identity_hash,run_limits) == (root/"requests.sqlite",owned.run_id,
                owned.identity_hash,cfg["run_limits"]), "wrong shared ledger identity")
        ledger = SimpleNamespace(role=fault,close=Mock())
        ledgers.append(ledger)
        return ledger
    def intercept(cls):
        def constructor(**kw):
            require(set(kw) == {"arm","primary_model","fallback_model","max_retries","max_completion_tokens",
                                "timeout_s","cache_dir","request_ledger","api_key","base_url"}, "unexpected model arguments")
            ledger = kw.pop("request_ledger")
            require(any(ledger is item for item in ledgers) and kw.pop("api_key") == "synthetic-only" and
                    kw.pop("base_url") == FAKE_URL, "non-fixture client settings")
            kw["cache_dir"] = str(Path(kw["cache_dir"]).relative_to(root))
            row = calls[ledger.role]
            require(not row, "duplicate model construction")
            row.update(kw,constructor=bindings.symbol(cls))
            return SimpleNamespace(role=ledger.role,cache=SimpleNamespace())
        return constructor
    def reasoner(model, *, mode):
        calls[model.role]["reasoning_mode"] = mode
        return object()
    class FastCaptured(Exception):
        pass
    def embed_ctor(**kw):
        require(set(kw) == {"base_url","model","timeout_s","max_retries","cache_dir","cache_budget",
                            "request_ledger","durable_reuse"} and kw["request_ledger"] is ledgers[0] and
                kw["cache_budget"].root == root/"private_cache/fast", "unexpected embedding arguments")
        embed.update({k:kw[k] for k in ("model","max_retries","timeout_s","base_url","durable_reuse")})
        embed["cache_dir"] = str(Path(kw["cache_dir"]).relative_to(root))
        raise FastCaptured
    def peer(model,role,path):
        require(model.role == role and path == root, "role attached to wrong transport peer")
        peers.append(role)
    pipe = Mock()
    pipe.recv.return_value = None  # shutdown immediately after slow initialization
    with ExitStack() as stack:
        def stub(obj, name, replacement):
            stack.enter_context(patch.object(obj,name,replacement))
        token = fixture.fixture_context.set((None,peer))
        stack.callback(fixture.fixture_context.reset,token)
        stub(rt,"validate_config",lambda *_: ({"scope":scope},slot))
        stub(rt.mp,"get_context",Mock(side_effect=AssertionError("worker spawn forbidden")))
        stub(rt,"settings_for",lambda *_: ({},{"api_key":"synthetic-only","base_url":FAKE_URL}))
        stub(rt,"RequestGuard",guard_ctor)
        stub(rt.common,"RequestLedger",ledger_ctor)
        stub(rt.common,"RunCacheBudget",lambda path,**_: SimpleNamespace(root=path))
        stub(transport,"PreSendCandidateModel",intercept(transport.PreSendCandidateModel))
        stub(rt,"DevelopmentChatModel",intercept(rt.DevelopmentChatModel))
        stub(rt.common,"PlanningService",lambda model,**_: SimpleNamespace(cache=SimpleNamespace()))
        stub(rt.common,"PreferenceReasoner",reasoner)
        stub(rt.common,"OllamaEmbedder",embed_ctor)
        stub(rt,"SlowTaskStore",lambda *_a,**_kw: object())
        try:
            rt.build_session(root,owned,cfg)
        except FastCaptured:
            pass
        else:
            raise AssertionError("fast constructor boundary not reached")
        rt.G6SlowProcess.entry(pipe,root,owned.run_id,owned.identity_hash,cfg)
    require(pipe.send.call_count == 1 and pipe.send.call_args.args[0]["status"] == "ready"
            and pipe.recv.call_count == pipe.close.call_count == 1, "unexpected slow lifecycle")
    require(len(ledgers) == 2 and all(l.close.call_count == 1 for l in ledgers), "ledger close mismatch")
    return dict(roles=calls,peer_order=peers,embedding=embed,embedding_digest_in_config=declared["embedding_digest"])


def compare(binding, observed, timeout):
    require(set(observed["roles"]) == {"fast","slow"}, "incomplete role set")
    for port in (binding.fast,binding.slow):
        expected = dict(arm=binding.arm,primary_model=port.chat_model,fallback_model=port.fallback_model,
                        max_retries=port.max_retries,max_completion_tokens=port.max_completion_tokens,
                        timeout_s=timeout,cache_dir=f"private_cache/{port.role}/llm",
                        constructor=port.constructor,reasoning_mode=binding.mode)
        require(observed["roles"][port.role] == expected, port.role+" model constructor mismatch")
    require(observed["peer_order"] == ["fast","slow"], "wrong transport peers")
    require(observed["embedding"] == dict(model=binding.embedding_model,max_retries=0,timeout_s=timeout,
            base_url="http://localhost:11434",durable_reuse=True,cache_dir="private_cache/fast/embedding")
            and observed["embedding_digest_in_config"] == binding.embedding_digest, "embedding declaration mismatch")


def score_boundary(slot,reference,binding):
    require(binding.scorer == bindings.symbol(review.frozen.slot_report), "unregistered score factory")
    pins = reference["input_sha256"]
    folder = review.FIXTURE/"runs"/slot["slot_id"]
    full = review.frozen.slot_report(folder,pins)
    cfg = review.load(folder/"config.json",pins["config.json"])
    study = review.load(folder/"study.json",pins["study.json"])
    require(study["arm"] == binding.arm and full["schema"] == binding.score_schema and
            full["preference_loss"] == reference["preference_loss"] and
            [w["preference_loss"] for w in full["windows"]] == reference["windows"] and
            tuple(tuple(w["window_s"]) for w in full["windows"]) == binding.windows, "scorer binding mismatch")
    goal = review.load(folder/"evaluation/targets.json",pins["evaluation/targets.json"])
    raw = bindings.sealed(folder/"trajectory.jsonl.gz",pins["trajectory.jsonl.gz"])
    rows = map(json.loads,gzip.decompress(raw).splitlines())
    partial = review.frozen.report_phase(cfg["users"][0], (r for r in rows if r["source_frame"] < 780),
                                         goal["targets"], study["evaluation_initial"]["gap_m"])
    # Hold the technical predicate positive to test the independent scoring condition.
    def point(s):
        return review.observed(dict(terminal="COMPLETED",technical=dict(technical_pass=True,
            checks=dict.fromkeys(review.TECH,True),sdk_sends={"fast":1,"slow":1}),score=s))
    require(point(full) and not point(partial) and partial["preference_loss"] is None
            and partial["identification_interval"] is not None, "missing window accepted or bounds lost")
    return dict(source="old_disclosed_fixture_only",full_frames=full["safety"]["observed_frames"],
                partial_frames=partial["safety"]["observed_frames"],full_point=True,partial_point=False,
                partial_window_statuses=[w["status"] for w in partial["windows"]])


def report():
    resolver = bindings.Resolver()
    plan,slots = inputs()
    refs = review.load(CONFIG,CONFIG_SHA)["historical"]["public_five"]
    rows, scores, controls = [], {}, {}
    with TemporaryDirectory() as tmp:
        for unit,arm in resolver.keys():
            b = resolver.resolve(unit,arm)
            projected = projection(b,plan["binding"])
            sample = capture(Path(tmp),slots[arm],projected,plan["scope"],b)
            compare(b,sample,plan["binding"]["timeout_s"])
            rows.append(dict(unit=unit,arm=arm,binding_sha256=b.fingerprint,observed=sample))
            if arm not in scores:
                scores[arm] = score_boundary(slots[arm],refs[slots[arm]["slot_id"]],b)
            if not controls:
                for name,decl,scope,reason in (
                    ("historical_embedding",plan["binding"],plan["scope"],"embedding declaration mismatch"),
                    ("ordinary_r4",projected,review.writer.SCOPE,"fast model constructor mismatch"),
                ):
                    wrong = capture(Path(tmp),slots[arm],decl,scope,b)
                    try:
                        compare(b,wrong,plan["binding"]["timeout_s"])
                    except ValueError as err:
                        require(str(err) == reason,"unexpected negative control outcome")
                    else:
                        raise AssertionError("negative control accepted")
                    controls[name] = dict(rejection=reason,fast_constructor=wrong["roles"]["fast"]["constructor"],
                                          observed_embedding=wrong["embedding"]["model"],scope=scope)
    return dict(status="PASS_DISCLOSED_FACTORY_COMPATIBILITY_ONLY",positions=rows,fixture_scores=scores,
                scope_used=fixture.SCOPE,negative_controls=controls,dispatchable=False,new_research_scores=0,cloud_requests=0,
                processes_spawned=0,installed_embedding_verified=False,formal_N=None,scientific_support="NOT_EVALUATED")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Fixed no-network constructor fixture only.")
    sys.addaudithook(guard)
    print(json.dumps(report(),indent=2,sort_keys=True,allow_nan=False))
