from copy import deepcopy
from dataclasses import replace
import io
import json

import pytest

from tests import g6_dev05_native_factory_fixture as probe


@pytest.fixture(scope="module")
def resolver():
    return probe.bindings.Resolver()


@pytest.fixture(scope="module")
def templates():
    return probe.inputs()


@pytest.fixture(scope="module")
def observation():
    return probe.report()


def test_each_native_entry_and_score_boundary(observation,resolver):
    rows = observation["positions"]
    assert [(r["unit"],r["arm"]) for r in rows] == list(resolver.keys())
    assert len(set(r["binding_sha256"] for r in rows)) == len(rows) == 10
    for row in rows:
        b = resolver.resolve(row["unit"],row["arm"])
        assert b.fingerprint == row["binding_sha256"]
        for role in ("fast","slow"):
            assert row["observed"]["roles"][role]["arm"] == b.arm
            assert row["observed"]["roles"][role]["cache_dir"] == f"private_cache/{role}/llm"
    scores = observation["fixture_scores"]
    assert len(scores) == 5
    controls = observation["negative_controls"]
    assert controls["historical_embedding"]["observed_embedding"] == "fixture-embed"
    assert controls["ordinary_r4"]["fast_constructor"].endswith(".DevelopmentChatModel")
    for s in scores.values():
        assert (s["full_frames"],s["partial_frames"]) == (300,180)
        assert s["full_point"] and not s["partial_point"]
        assert s["partial_window_statuses"] == ["observed","censored"]


@pytest.mark.parametrize("fault",["unmodified_fixture","other_scope","other_arm","wrong_token_cap",
                                  "different_chat","bad_digest","wrong_timeout"])
def test_misconfigured_factory_observation_fails(resolver,templates,tmp_path,fault):
    plan,slots = templates
    b = resolver.resolve(resolver.keys()[0][0],"fixed_profile")
    decl = probe.projection(b,plan["binding"])
    scope,slot = plan["scope"],slots[b.arm]
    if fault == "unmodified_fixture": decl = plan["binding"]
    elif fault == "other_scope": scope = probe.review.writer.SCOPE
    elif fault == "other_arm": slot = slots["full_history_direct"]
    elif fault == "wrong_token_cap": decl["max_completion_tokens"] -= 1
    elif fault == "different_chat": decl["chat_model"] = "ordinary"
    elif fault == "bad_digest": decl["embedding_digest"] = "wrong"
    elif fault == "wrong_timeout": decl["timeout_s"] -= 1
    actual = probe.capture(tmp_path,slot,decl,scope,b)
    with pytest.raises(ValueError,match="mismatch"):
        probe.compare(b,actual,plan["binding"]["timeout_s"])


@pytest.mark.parametrize("fault",["missing_peer","foreign_field","same_cache","same_role","fallback","retry"])
def test_observation_verifier_rejects_ambiguous_receipts(resolver,observation,fault):
    row = observation["positions"][0]
    b = resolver.resolve(row["unit"],row["arm"])
    actual = deepcopy(row["observed"])
    slow = actual["roles"]["slow"]
    if fault == "missing_peer": actual["peer_order"] = ["fast"]
    elif fault == "foreign_field": slow["target"] = "not-public"
    elif fault == "same_cache": slow["cache_dir"] = actual["roles"]["fast"]["cache_dir"]
    elif fault == "same_role": actual["roles"].pop("fast")
    elif fault == "fallback": slow["fallback_model"] = "ordinary"
    elif fault == "retry": slow["max_retries"] = 1
    with pytest.raises(ValueError):
        probe.compare(b,actual,45)


def test_hidden_input_never_reaches_either_role(resolver,templates,tmp_path,monkeypatch):
    plan,slots = templates
    b = resolver.resolve(*resolver.keys()[0])
    slot = deepcopy(slots[b.arm])
    decl = probe.projection(b,plan["binding"])
    original = io.open
    def no_evaluator(path,*args,**kwargs):
        if any(k in str(path) for k in ("/evaluation/","hidden-targets","/owner/")):
            raise AssertionError("factory opened evaluator data")
        return original(path,*args,**kwargs)
    monkeypatch.setattr(io,"open",no_evaluator)
    probe.compare(b,probe.capture(tmp_path,slot,decl,plan["scope"],b),45)
    slot["public_execution"]["targets"] = {"sentinel":"private"}
    with pytest.raises(ValueError,match="arm mismatch"):
        probe.capture(tmp_path,slot,decl,plan["scope"],b)


def test_conflicting_shared_chat_declaration_is_not_coerced(resolver,templates):
    b = resolver.resolve(*resolver.keys()[0])
    with pytest.raises(ValueError,match="different role settings"):
        probe.projection(replace(b,slow=replace(b.slow,chat_model="other")),templates[0]["binding"])


def test_compatibility_report_is_not_a_plan(tmp_path,observation):
    file = tmp_path/"non-executable.json"
    file.write_text(json.dumps(observation))
    assert not observation["dispatchable"] and observation["new_research_scores"] == 0
    with pytest.raises(PermissionError,match="development-only draft"):
        probe.review.native.validate_plan(file)
