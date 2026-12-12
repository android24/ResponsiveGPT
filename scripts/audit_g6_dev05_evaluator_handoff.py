"""Verify two disclosed native receipt/scorer handoffs. No dispatch or prospective input."""
import gzip
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import audit_g6_dev05_arm_bindings as binding
from scripts.audit_g6_dev04_criteria import ROOT, require, sealed
from responsivegpt.application.g6_presend_pair import slot_acceptance
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.interface.g6_cloud_development import ledger_cost

frozen = binding.frozen
CASES = {
    "0001": ("20261129_g6_presend_real_pair_live_v1", "20261129_g6_presend_real_pair_v1",
             "157158d01b9799d7f3a2c28ebec0e4e2a5a491ae38f9bc93bdb6c4a24b6c1102"),
    "0002": ("20261201_g6_pair_0002_live_v1", "20261201_g6_presend_real_pair_0002", binding.PAIR_FILES),
}
SCORER = {
    "scripts/report_g6_frozen_preference.py": "c66eb0fca124e537f582cf7362f4d3a7cb838d526a0ecfb8cc4b05597d66715c",
    "src/responsivegpt/evaluation/staged_preference.py": "801b091060320fcde0844589dfdea3a271966890871c02cd71f551fa38c0faab",
    "src/responsivegpt/evaluation/preference_fixed_windows.py": "2f7bcc453d4ee9ceff813ae79a3c6ea28d4b5d0ba78abd3b33ff47a478eb6b5b",
}
SCORE_FILES = ("config.json", "study.json", "run_identity.json", "evaluation/targets.json",
               "evaluation/scores.owner.json")
TRAJECTORY = "trajectory.jsonl.gz"


def guard(event, args):
    binding.guard(event, args)
    if event in ("open", "os.scandir") and "hidden-targets.json" in str(args[0]):
        raise PermissionError("no prospective targets in disclosed evaluator replay")


def ro(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def journal_trajectory(tmp, owner, count):
    lines = []
    with ro(tmp / "execution.sqlite") as db:
        require([json.loads(r[0]) for r in db.execute("SELECT body FROM owner")] == [owner],
                "execution journal owner mismatch")
        for frame, body, digest in db.execute(
            "SELECT frame_id,body,body_hash FROM phases WHERE phase='outcome' ORDER BY frame_id"
        ):
            row = unpack_body(body)
            require(frame == len(lines) and "source_frame" not in row and content_hash(row) == digest,
                    "outcome order or hash mismatch")
            lines.append(json.dumps(dict(source_frame=frame, **row), separators=(",", ":")).encode())
    require(len(lines) == count, "missing recorded outcomes")
    return gzip.compress(b"\n".join(lines), mtime=0)


def keyed(rows, key, expected):
    items = {r[key]: r for r in rows}
    require(len(items) == len(rows) and set(items) == set(expected), "unmatched or duplicate members")
    return items


def scored_slot(root, raw, spec, unit, targets, plan_hash, auth_hash, model, terminal, batch, tmp):
    arm, uid, sid = (spec[k] for k in ("arm", "unit_id", "slot_id"))
    folder = root / "runs" / sid
    pins = {p.removeprefix(str(folder) + "/"): h for p, h in raw.items() if p.startswith(str(folder) + "/")}
    def read(name):
        return binding.load(folder / name, pins[name])
    def stage(name):
        path = tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(sealed(folder / name, pins[name]))
    status = batch["status"]
    require(uid == unit["unit_id"] and sid == uid + "__" + arm and status == terminal["status"]
            and status in {"COMPLETED", "INTERRUPTED_OR_LAUNCH_FAILED"}, "slot or termination mismatch")
    for name in (*SCORE_FILES, "requests.sqlite"):
        stage(name)
    if "requests.sqlite-wal" in pins:
        stage("requests.sqlite-wal")
    cfg, study, owned, goal = (read(n) for n in SCORE_FILES[:4])
    entry = read("candidate-entry.json")
    expected_owner = (owned["run_id"], owned["identity_hash"])
    with ro(tmp / "requests.sqlite") as db:
        require(db.execute("SELECT run_id,identity_hash FROM owner").fetchall() == [expected_owner],
                "foreign request ledger")
    require((entry["run_id"], entry["execution_identity"]) == expected_owner and
            entry["plan_sha256"] == cfg["g6_binding"]["plan_sha256"] == plan_hash and
            cfg["g6_binding"]["authorization_sha256"] == auth_hash and cfg["g6_binding"]["slot_id"] == sid and
            entry["study_sha256"] == pins["study.json"] and entry["comparison"] == binding.writer.method_contract()
            and entry["effective_method"] == (binding.writer.METHOD if arm == "full" else arm),
            "candidate, slot or plan mismatch")
    require(study["arm"] == arm and cfg["users"] == [unit["user_id"]]
            and all(cfg[k] == v for k, v in spec["public_execution"].items())
            and cfg["initial"] == unit["adaptation_initial"] and
            study["evaluation_initial"] == spec["evaluation_initial"] == unit["evaluation_initial"]
            and goal["targets"] == targets and binding.prepared.target_fingerprint(targets[unit["user_id"]])
            == unit["target_fingerprint"], "wrong public inputs or evaluator target")
    cost = ledger_cost(tmp / "requests.sqlite", embedding_model=model)
    require(cost == batch["cost"] == terminal["cost"], "native cost or WAL mismatch")
    receipt = None
    receipt_file, result_file = "g6-technical-acceptance.json", "g6-development-result.json"
    if status == "COMPLETED":
        result = read(result_file)
        summary = result["summary"]
        require((result["unit_id"], result["arm"], result["formal_result"]) == (uid, arm, False)
                and summary["candidate_entry"] == entry and summary["run_id"] == owned["run_id"]
                and summary["source_frames"] == terminal["frames"], "wrong completed result")
        for name in ("g6-connection-fast.jsonl", "g6-connection-slow.jsonl", "g6-presend-dials.jsonl"):
            stage(name)
        receipt = slot_acceptance(tmp, summary, result["frozen_evaluation"], cost)
        require(receipt == read(receipt_file) == terminal["technical_review"], "native receipt mismatch")
        stage(TRAJECTORY)
        trajectory_pin = pins[TRAJECTORY]
        source = TRAJECTORY
    else:
        require(not {TRAJECTORY, receipt_file, result_file}.intersection(pins)
                and terminal.get("technical_review") is None, "unexpected interruption artifacts")
        owner = read("execution.owner.json")
        require((owner["run_id"], owner["identity_hash"]) == expected_owner, "foreign journal marker")
        stage("execution.sqlite")
        if "execution.sqlite-wal" in pins:
            stage("execution.sqlite-wal")
        data = journal_trajectory(tmp, owner, terminal["frames"])
        (tmp / TRAJECTORY).write_bytes(data)
        trajectory_pin = hashlib.sha256(data).hexdigest()
        source = "execution.sqlite"
    score_pins = {k: pins[k] for k in SCORE_FILES}
    score = frozen.slot_report(tmp, dict(score_pins, **{TRAJECTORY: trajectory_pin}))
    require(score["evaluation_context"] == unit["context_fingerprints"][2] and
            score["run_id"] == owned["run_id"] and score["target_identity"] == goal["identity"] and
            score["schema"] == frozen.VERSION and score["metric_version"] == binding.METRIC,
            "wrong independent scorer owner, metric or context")
    projection = dict(status=score["status"], value=score["preference_loss"], safety=score["safety"],
                      identification_interval=score["identification_interval"], integrity_errors=score["integrity_errors"],
                      window_count=len(score["windows"]), observed_window_count=sum(
                          w["status"] == "observed" for w in score["windows"]))
    require(projection == terminal["observed_only_rescore"], "historical score did not reproduce")
    return dict(unit=uid, arm=arm, slot_id=sid, plan_sha256=plan_hash, run_id=owned["run_id"],
                target_identity=goal["identity"], evaluation_context=unit["context_fingerprints"][2],
                terminal=status, technical=receipt, technical_sha256=pins.get(receipt_file),
                trajectory_source=source, trajectory_source_sha256=pins[source], score=score)


def pair(slots):
    require(set(slots) == {"full", "fixed_profile"}, "unexpected historical membership")
    full, fixed = (slots[k] for k in ("full", "fixed_profile"))
    for expected, s in (("full", full), ("fixed_profile", fixed)):
        score = s["score"]
        # These two archives used canonical indented JSON with one final newline.
        receipt = s["technical"]
        digest = None if receipt is None else hashlib.sha256(
            (json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()).hexdigest()
        require(digest == s["technical_sha256"], "swapped or altered technical receipt")
        require(s["arm"] == expected and s["slot_id"] == s["unit"] + "__" + expected and
                all(s[k] == score[k] for k in ("run_id", "target_identity", "evaluation_context"))
                and score["schema"] == frozen.VERSION and score["metric_version"] == binding.METRIC,
                "foreign score, arm or metric")
    require(all(full[k] == fixed[k] for k in ("unit", "plan_sha256", "target_identity", "evaluation_context")),
            "foreign comparison")
    comp = frozen.contrast(full["score"], fixed["score"])
    eligible = all(s["technical"] is not None and binding.observed(s) for s in (full, fixed))
    return dict(qualified=eligible, full_minus_fixed=comp["delta"] if eligible else None,
                physical_identification_interval=comp["identification_interval"], declared_pairs=1)


def replay(case):
    review_name, input_name, manifest_hash = CASES[case]
    review = Path("docs/verification") / review_name
    root = Path("docs/plans") / input_name
    m = binding.load(review / "manifest.json", manifest_hash)
    raw = m["raw"]
    def load(name):
        return binding.load(root / name, raw[str(root / name)])
    terminal = binding.load(review / "terminal-review.json", m["files"]["terminal-review.json"])
    plan, batch = load("development-plan.json"), load("batch-status.json")
    plan_hash, auth_hash = batch["plan_sha256"], batch["authorization_sha256"]
    require(plan_hash == raw[str(root / "development-plan.json")] == terminal["plan_sha256"] and
            auth_hash == raw[str(root / "authorization.json")] == terminal["authorization_sha256"] and
            raw[str(root / "batch-status.json")] == terminal["batch_sha256"] and
            batch["planned"] == 2 and batch["pending"] == 0, "wrong terminal batch")
    unit, = binding.load(root / plan["split"], plan["split_sha256"])["units"]
    targets = binding.load(root / plan["targets"], plan["targets_sha256"])["targets_by_unit"][unit["unit_id"]]
    specs = keyed(plan["slots"], "arm", ("full", "fixed_profile"))
    terms = keyed(terminal["arms"], "arm", specs)
    batches = keyed(batch["runs"], "slot_id", [s["slot_id"] for s in specs.values()])
    slots = {}
    for arm, spec in specs.items():
        with TemporaryDirectory() as tmp:
            slots[arm] = scored_slot(root, raw, spec, unit, targets, plan_hash, auth_hash,
                                     plan["binding"]["embedding_model"], terms[arm], batches[spec["slot_id"]], Path(tmp))
    return dict(manifest_sha256=manifest_hash, slots=slots, comparison=pair(slots))


def audit():
    for path, digest in SCORER.items():
        sealed(path, digest)
    cases = {case: replay(case) for case in CASES}
    design = binding.load(*binding.INPUTS["design"])
    controls = [a for a in design["order_within_each_unit"] if a != "full"]
    declared_units = len(binding.sealed_units())
    return dict(scope="disclosed_historical_handoff_only", scorer_sha256=SCORER, historical=cases,
                historical_qualified=sum(r["comparison"]["qualified"] for r in cases.values()),
                historical_planned=len(cases), prospective={arm: dict(qualified=0, planned=declared_units)
                    for arm in controls}, research_slots_executed=0, model_calls=0, dispatchable=False,
                formal_N=None, scientific_support="NOT_EVALUATED")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Fixed offline review; no arguments or execution mode.")
    sys.addaudithook(guard)
    print(json.dumps(audit(), sort_keys=True, indent=2, allow_nan=False))
