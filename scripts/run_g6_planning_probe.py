"""Prepare and exercise same-state planning contrasts offline on pinned G6 development data."""
import argparse
from contextlib import closing
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from responsivegpt.application.control_proposal import validate_control_proposal
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.domain.preference_state import content_hash

LINEAGE = ROOT / "docs/verification/20261129_g6_planning_trace_v1/lineage.json"
LINEAGE_SHA = "948e47a244d2cf3b9ccd9aae74c6cdf235de1160e87e2ce8f1b9128cc3b41224"
SOURCE_SHA = "e53cae7c7d28388c57bba8184527cb35ac1425e0e50fe99cf920909ae096d89c"
HINT = "\n\n    [Planning Thread Insight]"
REACTIVE = "\n\n    [Reactive Thread Constraints]"
PHASES = ("adaptation", "frozen")


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
        return h.hexdigest()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def selected(decisions):
    """Choose by eligibility and clock only, before looking at biases or outcomes."""
    return [min((t for t in decisions if t["phase"] == phase and t["status"] == "admitted"),
                key=lambda t: t["frame"], default=None) for phase in PHASES]


def wire_pair(request, on_hash, off_hash):
    check(content_hash(request) == on_hash, "archived on request differs")
    off = deepcopy(request)
    check([m["role"] for m in off["messages"]] == ["system", "user"], "unexpected wire roles")
    msg = off["messages"][1]
    before, marker, rest = msg["content"].partition(HINT)
    _, end, after = rest.partition(REACTIVE)
    check(marker and end and HINT not in rest and REACTIVE not in after, "ambiguous planning block")
    msg["content"] = before + end + after
    # Independent off fingerprint was obtained by rendering the production service
    # with only the hint disabled. A format change or extra removal must fail closed.
    check(on_hash != off_hash and content_hash(off) == off_hash, "masked request differs")
    return {"on": request, "off": off}


def prepare(archive):
    archive = archive.resolve(strict=True)
    check(digest(LINEAGE) == LINEAGE_SHA, "development cohort changed")
    tree = {str(p.relative_to(ROOT)): digest(p) for p in (ROOT / "src/responsivegpt").rglob("*.py")}
    check(content_hash(tree) == SOURCE_SHA, "frozen agent or controller changed")
    src = json.loads(LINEAGE.read_bytes())
    panel = dict(version="g6_planning_same_state_probe_v1", cohort_sha256=LINEAGE_SHA,
                 runner_sha256=digest(Path(__file__)), agent_sha256=SOURCE_SHA, scope="development_single_tick_only",
                 selection="first_admitted_by_source_frame_per_unit_phase", cases=[], unavailable=[])
    states = {}
    for i, unit in enumerate(sorted(src["units"], key=lambda u: u["unit"])):
        slot = unit["slot"]
        ledger_name, = (n for n in src["inputs"] if n.endswith("/" + slot + "/requests.sqlite"))

        def member(name):
            rel = str(Path(ledger_name).with_name(name))
            path = (archive / rel).resolve(strict=True)
            check(archive in path.parents and digest(path) == src["inputs"][rel], "archive member drift: " + rel)
            return path

        db = member("requests.sqlite")
        # This frozen Full panel has no live WAL pages. Never open a source DB
        # read-write or silently discard WAL content from a different archive.
        check(member("requests.sqlite-wal").stat().st_size == 0, "nonempty WAL outside frozen panel")
        picks = selected(unit["decisions"])
        frames = {t["frame"] for t in picks if t}
        with gzip.open(member("trajectory.jsonl.gz"), "rt") as f:
            execution = {r["source_frame"]: r["execution"] for r in map(json.loads, f) if r["source_frame"] in frames}
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            for j, (phase, t) in enumerate(zip(PHASES, picks)):
                base = dict(unit=unit["unit"], slot=slot, phase=phase, source_status=unit["status"])
                if t is None:
                    panel["unavailable"].append(dict(base, reason="no_observed_admitted_tick"))
                    continue
                row = conn.execute("select request from attempts where attempt_id=? and state='parsed' "
                                   "and context='reactive' and identity=?", (t["reactive_attempt"], t["identity"])).fetchone()
                check(row is not None, "missing original fast attempt")
                pair = wire_pair(json.loads(row[0]), t["wire_sha256"], t["masked_request_hash"])
                x = execution[t["frame"]]
                identity = json.loads(pair["on"]["messages"][1]["content"].rsplit("\n", 1)[-1])
                obs, snapshot = x["observation"], x["effective_snapshot"]
                check(identity["user_id"] == obs["user_id"] == snapshot["user_id"]
                      and identity["snapshot_hash"] == t["snapshot"] == snapshot["effective_hash"]
                      and identity["decision_id"] == t["decision_id"] and obs["source_frame"] == t["frame"],
                      "decision and physical state differ")
                check(controller(obs, snapshot["values"], bias=t["bias"])["final_accel_mps2"] == t["final_accel"],
                      "historical control does not reproduce")
                key = f"{unit['unit']}:{phase}:{t['frame']}"
                first, second = ("on", "off") if (i + j) % 2 == 0 else ("off", "on")
                panel["cases"].append(dict(base, key=key, frame=t["frame"], decision_id=t["decision_id"],
                    snapshot=t["snapshot"], state_sha256=content_hash([obs, snapshot["values"]]),
                    on=t["wire_sha256"], off=t["masked_request_hash"], order=[first, second, "repeat"],
                    repeat_of=first, model=pair["on"]["model"]))
                states[key] = (pair, identity, obs, snapshot["values"])
    panel["planned_draws"] = 3 * len(states)
    return panel, states


def save_new(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")


def run_fixture(panel, states, draw, emit):
    """Uncached independent fixture invocations; never treat fixture responses as model evidence."""
    rows = []
    halted = False
    for case in panel["cases"]:
        pair, identity, obs, values = states[case["key"]]
        outputs = {}
        for arm in case["order"]:
            kind = case["repeat_of"] if arm == "repeat" else arm
            record = dict(scope="synthetic_fixture_only", key=case["key"], arm=arm,
                          request_sha256=case[kind], status="not_started")
            if not halted:
                try:
                    request = deepcopy(pair[kind])
                    check(content_hash(request) == case[kind], "request identity drift")
                    raw = draw(request)
                    check(isinstance(raw, dict) and set(raw) == {"longitudinal_bias_mps2"}, "invalid bias-only reply")
                    bias = validate_control_proposal({**identity, **raw}, identity)["longitudinal_bias_mps2"]
                    action = controller(obs, values, bias=bias)
                    outputs[arm] = (bias, action["final_accel_mps2"])
                    record.update(status="ok", bias=bias, accel=outputs[arm][1],
                                  execution_status=action["execution_status"])
                except Exception as exc:
                    halted = True
                    record.update(status="failed", error_type=type(exc).__name__)
            emit(record)
        contrasts = {}
        for name, a, b in [("on_minus_off", "on", "off"), ("repeat_minus_original", "repeat", case["repeat_of"])]:
            contrasts[name] = (dict(bias=outputs[a][0]-outputs[b][0], accel=outputs[a][1]-outputs[b][1])
                               if a in outputs and b in outputs else None)
        rows.append(dict(unit=case["unit"], phase=case["phase"], key=case["key"], **contrasts))
    summaries = []
    for unit in sorted({r["unit"] for r in rows} | {r["unit"] for r in panel["unavailable"]}):
        unit_rows = [r for r in rows if r["unit"] == unit]
        summary = dict(unit=unit, planned_cases=len(unit_rows))
        for contrast in ("on_minus_off", "repeat_minus_original"):
            ds = [r[contrast] for r in unit_rows if r[contrast] is not None]
            summary[contrast] = dict(observed=len(ds), mean_abs={
                k: sum(abs(d[k]) for d in ds) / len(ds) if ds else None for k in ("bias", "accel")})
        summaries.append(summary)
    return dict(scope="synthetic_fixture_only", new_model_calls=0, status="failed" if halted else "complete",
                panel_sha256=content_hash(panel), cases=rows, units=summaries, unavailable=panel["unavailable"])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["prepare", "fixture"])
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--panel", type=Path, required=True, help="new panel for prepare; sealed input for fixture")
    p.add_argument("--output", type=Path, help="new fixture output directory")
    p.add_argument("--fixture", choices=["null", "hint-sensitive"], default="null")
    a = p.parse_args(argv)
    if (a.mode == "fixture") != bool(a.output):
        p.error("--output is required for fixture only")
    destination = (a.output or a.panel).resolve()
    if destination == a.archive.resolve() or a.archive.resolve() in destination.parents:
        p.error("refusing to write inside source archive")
    with patch.object(socket, "socket", side_effect=AssertionError("offline probe")) as guard:
        panel, states = prepare(a.archive)
        if a.mode == "prepare":
            save_new(a.panel, panel)
        else:
            check(json.loads(a.panel.read_bytes()) == panel, "sealed panel differs; no draws made")
            a.output.mkdir(exist_ok=False)
            def draw(request):
                signal = a.fixture == "hint-sensitive" and HINT in request["messages"][1]["content"]
                return {"longitudinal_bias_mps2": 1.0 if signal else 0.0}
            with (a.output / "draws.jsonl").open("x") as log:
                def emit(record):
                    log.write(json.dumps(dict(record, fixture=a.fixture), sort_keys=True) + "\n")
                    log.flush()
                report = run_fixture(panel, states, draw, emit)
            save_new(a.output / "summary.json", dict(report, fixture=a.fixture))
            if report["status"] != "complete":
                return 1
        guard.assert_not_called()
        print(f"{a.mode}: {len(states)} states, {panel['planned_draws']} planned draws, 0 model calls")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
