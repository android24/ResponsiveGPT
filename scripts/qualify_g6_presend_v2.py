"""Gate all five native mechanical fixture configurations before claiming the batch."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from scripts import g6_five_arm_fairness as fairness, qualify_g6_presend as native
from responsivegpt.application import g6_presend_pair as pair
from responsivegpt.domain.preference_state import canonical, content_hash


def require(ok, message):
    if not ok:
        raise ValueError(message)


_guard_depth = 0
_guard_installed = False


def _fixture_guard(event, args):
    if not _guard_depth:
        return
    if event in {"socket.connect", "socket.getaddrinfo", "socket.bind", "socket.sendto"}:
        raise PermissionError("network excluded from mechanical fixture")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0]))
        if "20261108_g6_holdout_pool_v1" in path.parts:
            raise PermissionError("formal pool read refused: " + path.name)
        if path.name == ".env":
            raise PermissionError("account settings excluded from mechanical fixture")


@contextmanager
def fixture_only():
    # Process-wide while active (including SDK threads). The native spawned worker
    # independently installs its own socket guard. Do not restrict later tests.
    global _guard_depth, _guard_installed
    if not _guard_installed:
        sys.addaudithook(_fixture_guard)
        _guard_installed = True
    _guard_depth += 1
    try:
        yield
    finally:
        _guard_depth -= 1


@dataclass(frozen=True)
class Input:
    arm: str
    sid: str
    config: str  # Freeze the actual constructor argument, not a recipe to normalize it again.
    gap: float


@dataclass(frozen=True)
class Batch:
    path: Path
    plan_sha: str
    ticket_sha: str
    contract_sha: str
    wall_seconds: int
    slots: tuple

    def report(self):
        return dict(status="FIVE_NATIVE_CONFIGS_CHECKED_NOT_ADMISSION", plan_sha256=self.plan_sha,
                    contract_sha256=self.contract_sha, declared_arms=len(self.slots),
                    configs={s.arm: hashlib.sha256(s.config.encode()).hexdigest() for s in self.slots},
                    model_calls=0, new_samples=0)


def ticket_body(plan_sha):
    return dict(plan_sha256=plan_sha, cloud_inference_allowed=False)


def preflight(path, draft_path=fairness.DRAFT):
    path = Path(path).resolve()
    draft = json.loads(Path(draft_path).read_bytes(), object_pairs_hook=fairness.unique_fields)
    contract_sha = fairness.validate(draft)
    reference = fairness.sealed_json(fairness.FIXTURE / "development-plan.json", fairness.PLAN_SHA)
    data = path.read_bytes()
    plan = json.loads(data, object_pairs_hook=fairness.unique_fields)
    h = hashlib.sha256(data).hexdigest()
    require(plan.get("scope") == native.presend.SCOPE, "only the disclosed pre-send mechanical fixture")
    require([s["arm"] for s in plan["slots"]] == [s["arm"] for s in draft["arms"]], "five arms in fixed order")
    # Only the filing location and a reviewed current source inventory can change.
    for key in ("execution_path", "source_sha256"):
        reference.pop(key)
    require(canonical({k:v for k,v in plan.items() if k not in ("execution_path","source_sha256")}) ==
            canonical(reference), "fixture schedule, subjects, permissions, inputs or budget drift")
    require(plan["execution_path"] == str(path), "owner path mismatch")
    require(h == fairness.PLAN_SHA or content_hash(plan["source_sha256"]) == fairness.SOURCE_SHA,
            "unreviewed fixture source inventory")
    seal = fairness.sealed_json(ROOT / pair.INTEGRATION, pair.INTEGRATION_SHA)
    for key in ("scripts/qualify_g6_presend.py", "tests/g6_presend_wire.py", "tests/test_g6_cloud_development.py"):
        require(native.contract.sha(ROOT / key) == seal["inputs"][key], "changed fixture dependency: " + key)
    def receipt(p):
        return fairness.sealed_json(p, seal["raw"][str(p.relative_to(ROOT))])

    ticket = path.with_name("offline-fixture.json")
    # claim_once writes exactly this JSON, with neither indentation nor trailing newline.
    th = hashlib.sha256(json.dumps(ticket_body(h), ensure_ascii=False).encode()).hexdigest()
    common = draft["common"]
    prepared = []
    for spec, slot in zip(draft["arms"], plan["slots"], strict=True):
        arm, sid = spec["arm"], slot["slot_id"]
        archived = fairness.FIXTURE / "runs" / sid
        cfg = native.contract.normalize_config(slot["public_execution"], binding=plan["binding"], plan_path=path,
                 plan_sha256=h, authorization_path=ticket, authorization_sha256=th, slot_id=sid)
        expected = receipt(archived / "config.json")
        expected["g6_binding"].update(plan_path=str(path), plan_sha256=h,
                                      authorization_path=str(ticket), authorization_sha256=th)
        require(canonical(cfg) == canonical(expected), arm + ": normalized constructor input differs")
        require((cfg["update_rule"], cfg["reasoning_mode"]) == (spec["update_rule"], spec["reasoning_mode"])
                and cfg["run_limits"] == common["public_inputs"]["run_limits"]
                and cfg["g6_binding"]["study_method"] == draft["method"], arm + ": method or budget mismatch")
        study = receipt(archived / "study.json")
        score = receipt(archived / "offline-frozen-score.json")
        require(study["arm"] == arm and study["evaluation_initial"] == slot["evaluation_initial"]
                and study["adaptation_feedback_limit"] == spec["adaptation_feedback_limit"]
                and study["feedback_query_indices"] == common["query_indices_per_episode"]
                and [p["source_frames"] for p in study["phases"]] ==
                    [common["adaptation_frames"],common["frozen_frames"]]
                and [p["learning"] for p in study["phases"]] == [True,False]
                and study["evaluation_feedback"] == common["frozen_feedback"]
                and study["collision_rule"] == common["collision_rule"], arm + ": runner study mismatch")
        require(score["metric_version"] == common["metric"] and
                [w["window_s"] for w in score["windows"]] == common["frozen_windows_s"], arm + ": scoring mismatch")
        prepared.append(Input(arm, sid, canonical(cfg), slot["evaluation_initial"]["gap_m"]))
    return Batch(path, h, th, contract_sha, plan["budgets"]["max_wall_time_s"], tuple(prepared))


@fixture_only()
def run(path, draft_path=fairness.DRAFT):
    native.cli.gate()
    batch = preflight(path, draft_path)
    folder = batch.path.parent
    # Historical inputs can be projected for comparison, never reopened for execution.
    if folder == fairness.FIXTURE or any((folder/name).exists() for name in
            ("runs","offline-status.json","authorization.json","offline-fixture.json","batch-started.json")):
        raise PermissionError("owned or historical fixture; no resume/replay")
    plan = native.contract.validate_plan(batch.path)
    require(native.contract.sha(batch.path) == batch.plan_sha, "plan changed during native admission")
    require(plan["scope"] == native.presend.SCOPE, "native qualification scope required")
    targets = fairness.sealed_json(folder / plan["targets"], plan["targets_sha256"])["targets_by_unit"][native.presend.UID]
    old = ROOT / "docs/verification/20261129_g6_r4_unit2_reconcile_v1/manifest.json"
    reference = fairness.sealed_json(old, "64f47263d538682f24de1940a3bb153f2217888b9a764467795a573b49535917")["raw"]
    ticket = folder / "offline-fixture.json"
    native.cli.claim_once(ticket, ticket_body(batch.plan_sha))
    require(native.contract.sha(ticket) == batch.ticket_sha, "receipt encoding differs from preflight")
    deadline = native.cli.wall_seconds() + batch.wall_seconds
    native.cli.claim_once(folder / "batch-started.json", dict(scope=plan["scope"],supervisor_pid=os.getpid(),
                          deadline_wall_s=deadline,power_guard=None,plan_sha256=batch.plan_sha))
    state = dict(plan_sha256=batch.plan_sha, contract_sha256=batch.contract_sha, status="RUNNING",
                 slots={s.arm:"NOT_STARTED" for s in batch.slots}, results=[], scientific_support="NOT_EVALUATED")
    status = folder / "offline-status.json"
    native.cli.atomic_json(status, state)
    try:
        for slot in batch.slots:
            state["slots"][slot.arm] = "EXECUTING"
            native.cli.atomic_json(status,state)
            root = folder / "runs" / slot.sid
            cfg = json.loads(slot.config)
            native.cli.claim_once(folder / (slot.sid+".started.json"),dict(scope=plan["scope"],slot_id=slot.sid,
                deadline_wall_s=min(deadline,native.cli.wall_seconds()+cfg["g6_binding"]["binding"]["max_wall_time_s"])))
            with native.fixture(batch.path, root):
                runner = native.InMemoryRunner(root,cfg,targets)
                try:
                    require(canonical(runner.config) == slot.config, "runner did not retain checked configuration")
                    summary = runner.run()
                    require(summary["technical_complete"], summary["status"])
                    rows = [dict(source_frame=f,**r) for f,r in runner.store.rows("outcome")]
                    score = native.score_frozen_phase(cfg["users"][0],rows,targets=targets,initial_gap_m=slot.gap)
                    native.cli.atomic_json(root/"offline-frozen-score.json",score)
                finally:
                    runner.close()
            state["results"].append(native.compare(root,slot.arm,score,reference))
            state["slots"][slot.arm] = "VERIFIED"
            native.cli.atomic_json(status,state)
        state["status"] = "OFFLINE_QUALIFIED"
    except BaseException as exc:
        state["status"] = "STOPPED"
        state["error_type"] = type(exc).__name__
        for arm, current in state["slots"].items():
            if current == "EXECUTING":
                state["slots"][arm] = "FAILED_OR_INTERRUPTED"
        raise
    finally:
        native.cli.atomic_json(status,state)
    return state


@fixture_only()
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check","qualify"))
    parser.add_argument("--plan", type=Path, default=fairness.FIXTURE / "development-plan.json")
    parser.add_argument("--draft", type=Path, default=fairness.DRAFT)
    args = parser.parse_args(argv)
    result = preflight(args.plan,args.draft).report() if args.action=="check" else run(args.plan,args.draft)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
