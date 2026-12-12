"""Show or check the non-dispatchable C1/R4 five-arm development contract."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from responsivegpt.application import g6_cloud_contract as cloud
from responsivegpt.application import g6_window_candidate as writer
from responsivegpt.application.g6_matched_controls import FEEDBACK_QUERY_INDICES
from responsivegpt.application.g6_matched_controls_v2 import ARMS
from responsivegpt.application.g6_staged import ADAPT_FRAMES, TOTAL_FRAMES
from responsivegpt.application.longitudinal_risk import CONTROLLER_VERSION, MODEL_VERSION
from responsivegpt.domain.preference_state import canonical, content_hash
from responsivegpt.evaluation.staged_preference import VERSION as METRIC, WINDOWS


SCHEMA = "g6_c1_r4_five_arm_fairness_draft_v2"
SCOPE = "PUBLIC_CONTRACT_ONLY_NOT_A_DEVELOPMENT_RUN"
DRAFT = ROOT / "docs/plans/20261205_g6_fixture_admission_v1/fairness-draft.json"
FIXTURE = ROOT / "docs/plans/20261129_g6_presend_integration_v1"
PLAN_SHA = "aa481fb9603eab0b48ec98775514866d34425a03922cd60714a07bf0b03a543a"
STUDY_SHA = "00a9c9dee781175c467a0b2b95352b3270f85db52b13a1871db501bb49661164"
SOURCE_SHA = "202627fbbeab34f0dcaa026a2e9f964bba26bcfb6071536b658cffe13724d1bd"
POLICIES = {
    "fixed_profile": "record_p1_no_persistent_write",
    "full_history_direct": "complete_owned_history_fast_and_slow_with_transparent_writer",
    "transparent_update": "deterministic_preference_approval_at_shared_collection_clock",
    "respond_pattern_plus_transparent": "owned_low_risk_pattern_correction_plus_transparent_writer",
    "full": "source_time_window_writer_on_risk_conditioned_proposal",
}


def sealed_json(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"public fixture identity changed: {path.name}")
    return json.loads(data)


def expected_contract():
    # Read only public fixture declarations; never follow its target, split or pool paths.
    old = sealed_json(FIXTURE / "development-plan.json", PLAN_SHA)
    study = sealed_json(FIXTURE / "runs/dev-cloud-r4-presend-fixture__fixed_profile/study.json", STUDY_SHA)
    sources = cloud.source_hashes()
    if content_hash(sources) != SOURCE_SHA or old["candidate"] != writer.method_contract():
        raise ValueError("R4 implementation changed; review a new contract version")
    if list(POLICIES) != list(ARMS) or [s["arm"] for s in old["slots"]] != list(ARMS):
        raise ValueError("reference arm set/order changed")
    transport = old["presend"]
    for path, key in (("scripts/g6_presend_transport.py", "adapter_sha256"),
                      ("docs/plans/20261129_g6_presend_v1/transport-policy.json", "policy_sha256")):
        if cloud.sha(ROOT / path) != transport[key]:
            raise ValueError("pre-send transport changed")

    arms = []
    common = None
    for slot in old["slots"]:
        arm = slot["arm"]
        cfg = slot["public_execution"]
        public = {k: cfg[k] for k in ("initial", "programs", "protocol", "feedback_program", "max_frames", "run_limits")}
        public["evaluation_initial"] = slot["evaluation_initial"]
        if common is None:
            common = public
        elif public != common:
            raise ValueError("public fixture does not have matched inputs and limits")
        arms.append(dict(arm=arm, reasoning_mode=cfg["reasoning_mode"], update_rule=cfg["update_rule"],
                         preference_policy=POLICIES[arm], adaptation_feedback_limit=study["adaptation_feedback_limit"]))
    if (common["max_frames"] != TOTAL_FRAMES or list(FEEDBACK_QUERY_INDICES) != study["feedback_query_indices"]
            or ADAPT_FRAMES != 600 or [p["source_frames"] for p in study["phases"]] != [[0,600],[600,900]]):
        raise ValueError("fixture phase or query clock differs from the native study")
    binding = old["binding"]
    return dict(schema_version=SCHEMA, scope=SCOPE, claim="C1", dispatchable=False,
                authorized_requests=0, new_development_units=0, formal_N=None, method=old["candidate"],
                provenance=dict(public_fixture_plan_sha256=PLAN_SHA, public_study_sha256=STUDY_SHA,
                                source_inventory_sha256=SOURCE_SHA, source_files=len(sources)),
                arms=arms,
                common=dict(public_inputs=common, model_fixture=dict(chat=binding["chat_model"],
                            embedding=binding["embedding_model"], generation=binding["generation"],
                            public_binding_sha256=content_hash(binding)),
                            presend=dict(adapter_sha256=transport["adapter_sha256"],
                                         policy_sha256=transport["policy_sha256"], roles=transport["roles"]),
                            comparison_caps=dict(wall_s_per_arm=binding["max_wall_time_s"],
                                                 total=old["budgets"]),
                            available_information="own public observations and arrived controlled P1; no evaluator target",
                            adaptation_frames=[0, ADAPT_FRAMES], frozen_frames=[ADAPT_FRAMES, TOTAL_FRAMES],
                            query_indices_per_episode=list(FEEDBACK_QUERY_INDICES),
                            frozen_feedback=study["evaluation_feedback"], frozen_learning=False,
                            controller=CONTROLLER_VERSION, risk_model=MODEL_VERSION, metric=METRIC,
                            frozen_windows_s=[list(w) for w in WINDOWS], collision_rule=study["collision_rule"]),
                accounting=dict(declared_arms=len(ARMS), planned_full_vs_baseline_contrasts=len(ARMS)-1,
                                preserve_failed_and_unstarted=True, stop_policy=old["stop_policy"]))


def validate(draft):
    if not isinstance(draft, dict) or (draft.get("schema_version"), draft.get("scope")) != (SCHEMA, SCOPE):
        raise ValueError("not an offline C1 fairness draft")
    arms = draft.get("arms")
    if type(arms) is not list or [a.get("arm") if isinstance(a, dict) else None for a in arms] != list(ARMS):
        raise ValueError("five named arms required in the fixed order")
    for arm in arms:
        count = arm.get("adaptation_feedback_limit")
        if type(count) is not int or count != 2 * len(FEEDBACK_QUERY_INDICES):
            raise ValueError(f"{arm['arm']}: exactly eight adaptation feedback opportunities required")
    expected = expected_contract()
    if set(draft) != set(expected):
        raise ValueError("unexpected or missing contract fields")
    for key in expected:
        # JSON canonicalization also distinguishes False from 0, and true from 1.
        if canonical(draft[key]) != canonical(expected[key]):
            raise ValueError(f"frozen contract mismatch: {key}")
    return content_hash(draft)


def unique_fields(items):
    obj = {}
    for k, v in items:
        if k in obj:
            raise ValueError(f"duplicate JSON field: {k}")
        obj[k] = v
    return obj


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    actions.add_parser("show", help="print the public contract; does not create files")
    check = actions.add_parser("check", help="validate a draft; does not prepare or authorize anything")
    check.add_argument("draft", type=Path, nargs="?", default=DRAFT)
    args = cli.parse_args(argv)
    try:
        if args.action == "show":
            print(json.dumps(expected_contract(), indent=2))
        else:
            with args.draft.open() as stream:
                digest = validate(json.load(stream, object_pairs_hook=unique_fields))
            print(json.dumps(dict(status="VALID_NON_DISPATCHABLE_DRAFT", contract_sha256=digest,
                                  arms=len(ARMS), dispatchable=False)))
    except (ValueError, OSError) as exc:
        cli.exit(2, f"Rejected: {exc}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
