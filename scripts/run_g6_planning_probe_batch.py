"""Bound, single-use transport for the frozen G6 development planning probe."""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_g6_planning_probe as probe
from responsivegpt.application.g6_cloud_contract import G6_BASE_URL, g6_api_settings
from responsivegpt.application.g6_cloud_runtime import DevelopmentChatModel
from responsivegpt.infrastructure.account_config import load_private_env
from responsivegpt.infrastructure.request_ledger import RequestLedger, normalize_usage

PANEL = probe.ROOT / "docs/verification/20261129_g6_planning_probe_v1/panel.json"
PANEL_SHA = "1b71f2aaf8919f0488a57acc4952d5e07d2197439ad4ffd97cef6bc120180440"
LIVE = probe.ROOT / "runs/g6_planning_probe_live_v1"
CAP = 645168
MODEL = "gpt-5.2"
VERSION = "g6_planning_probe_transport_v1"


def gate():
    result = subprocess.run([sys.executable, str(probe.ROOT / "scripts/check_route_acceptance.py"),
                             "--before", "G6"], check=True, capture_output=True, text=True)
    status = json.loads(result.stdout)
    probe.check(status["registry_integrity"] == "PASS" and status["stage_status"]["G6"] == "IN_PROGRESS"
                and not status["formal_protocol_frozen"], "not an open development gate")


def contract(archive, directory, scope):
    gate()
    probe.check(scope in ("mock", "live"), "unknown scope")
    if scope == "live":
        probe.check(directory == LIVE and directory.resolve() == LIVE, "single canonical live directory required")
    probe.check(archive.resolve() not in (directory.resolve(), *directory.resolve().parents), "read-only archive")
    panel, states = probe.prepare(archive)
    probe.check(probe.digest(PANEL) == PANEL_SHA and json.loads(PANEL.read_bytes()) == panel, "panel differs")
    draws = []
    for case in panel["cases"]:
        for arm in case["order"]:
            kind = case["repeat_of"] if arm == "repeat" else arm
            req = states[case["key"]][0][kind]
            probe.check(set(req) == {"model", "messages", "max_completion_tokens"} and
                        (req["model"], req["max_completion_tokens"]) == (MODEL, 2048), "wire settings changed")
            reserve = req["max_completion_tokens"] + sum(len(m["content"].encode())+256 for m in req["messages"])
            draws.append(dict(index=len(draws), key=case["key"], unit=case["unit"], phase=case["phase"],
                              arm=arm, condition=kind, request_sha256=case[kind], reservation=reserve))
    probe.check(len(draws) == 39 and sum(d["reservation"] for d in draws) == CAP, "cap drift")
    return dict(version=VERSION, scope=scope, directory=str(directory), runner_sha256=probe.digest(Path(__file__)),
                panel_sha256=PANEL_SHA, agent_sha256=panel["agent_sha256"], endpoint=G6_BASE_URL,
                model=MODEL, cache=False, retries=0, fallback=None, timeout_s=45, max_wall_s=1800,
                limits=dict(max_attempts=39, max_tokens=CAP, stop_on_unresolved=True),
                disclosure="Controlled simulated development state, profile, feedback memory, retrieved evidence, "
                           "optional planning hint and decision identity only; no raw CSV, manuscript or hidden targets.",
                unavailable=panel["unavailable"], draws=draws), states


def approval(directory, plan):
    path = directory / "authorization.json"
    if path.is_symlink() or not path.is_file():
        raise PermissionError("New explicit single-use approval is required")
    auth = json.loads(path.read_bytes())
    if not (isinstance(auth, dict) and auth.get("status") == "AUTHORIZED_SINGLE_USE_DEVELOPMENT"
            and auth.get("explicit_user_approval") is True and isinstance(auth.get("approval_text"), str)
            and auth["approval_text"].strip() and auth.get("version") == VERSION
            and auth.get("plan_sha256") == probe.digest(directory / "plan.json") and auth.get("limits") == plan["limits"]):
        raise PermissionError("Approval must bind this exact probe plan and budget")


@contextmanager
def send_deadline(deadline):
    # HTTP timeouts apply to individual socket operations; bound the whole send as well.
    left = deadline-time.monotonic()
    if left <= 0:
        raise TimeoutError("probe deadline")
    def expired(*_):
        raise TimeoutError("probe deadline")
    old = signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, left)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


class ProbeModel(DevelopmentChatModel):
    def _send_request(self, kwargs):
        probe.check(probe.content_hash(kwargs) == self.expected_wire_sha, "refuse altered outbound request")
        with send_deadline(min(self.deadline, time.monotonic()+self.timeout_s)):
            return super()._send_request(kwargs)


def response(row, identity):
    probe.check(hashlib.sha256(row["response"].encode()).hexdigest() == row["response_sha256"], "response drift")
    envelope = json.loads(row["response"])
    saved = envelope["provider_response"]["raw_response"]
    usage = normalize_usage(saved.get("usage"))
    probe.check(not envelope["protocol_error"] and saved["model"] == MODEL and usage is not None and
                usage == json.loads(row["usage"]) and usage["total_tokens"] <= row["reservation"],
                "model, usage or reservation mismatch")
    pid = saved.get("id")
    probe.check(isinstance(pid, str) and pid.strip(), "missing provider response ID")
    def unique(items):
        obj = dict(items)
        probe.check(len(obj) == len(items), "duplicate response field")
        return obj
    raw = json.loads(saved["choices"][0]["message"]["content"], object_pairs_hook=unique)
    probe.check(isinstance(raw, dict) and set(raw) == {"longitudinal_bias_mps2"}, "invalid output fields")
    return pid, probe.validate_control_proposal({**identity, **raw}, identity)["longitudinal_bias_mps2"]


def _dispatch(plan, states, directory, settings):
    # Claim is never removed, including on process death; inspect is the only recovery operation.
    probe.check(json.loads((directory/"plan.json").read_bytes()) == plan and
                settings["base_url"] == G6_BASE_URL, "unbound plan or endpoint")
    auth_sha = None
    if plan["scope"] == "live":
        probe.check(directory == LIVE == directory.resolve(), "live path mismatch")
        approval(directory, plan)
        auth_sha = probe.digest(directory/"authorization.json")
    else:
        probe.check(plan["scope"] == "mock" and settings["api_key"] == "offline", "unexpected mock credentials")
    run = directory / "batch"
    run.mkdir(mode=0o700, exist_ok=False)
    binding = probe.content_hash(plan)
    probe.save_new(run/"claim.json", dict(plan_identity=binding, plan_sha256=probe.digest(directory/"plan.json"),
                                         authorization_sha256=auth_sha, scope=plan["scope"]))
    deadline = time.monotonic()+plan["max_wall_s"]
    stop = None
    with closing(RequestLedger(run / "requests.sqlite", run_id=VERSION+":"+plan["scope"], identity_hash=binding,
                               run_limits=plan["limits"])) as ledger:
        model = ProbeModel(**settings, primary_model=MODEL, max_retries=0, timeout_s=plan["timeout_s"],
                           cache_enabled=False, request_ledger=ledger)
        used = set()
        try:
            for d in plan["draws"]:
                try:
                    probe.check(time.monotonic() < deadline, "wall budget exhausted")
                    pair, identity, obs, values = states[d["key"]]
                    req = pair[d["condition"]]
                    model.expected_wire_sha = d["request_sha256"]
                    model.deadline = deadline
                    model.set_request_scope(plan=binding, index=d["index"], key=d["key"], arm=d["arm"])
                    with model.usage_context("reactive"), model.phase_usage_context(d["phase"]):
                        # Already formatted wire messages. No completion cache, fallback, or JSON repair.
                        model._complete("", "", MODEL, messages=req["messages"], max_completion_tokens=req["max_completion_tokens"])
                    try:
                        row = ledger.db.execute("select * from attempts where attempt_id=?", (model.last_attempt_id,)).fetchone()
                        pid, bias = response(row, identity)
                        probe.check(pid not in used, "provider returned a duplicate response ID")
                        probe.controller(obs, values, bias=bias)
                        used.add(pid)
                    except Exception as exc:
                        model.record_validation_failure(exc)
                        raise
                    ledger.mark(model.last_attempt_id, "parsed")
                except Exception as exc:
                    stop = dict(index=d["index"], error_type=type(exc).__name__)
                    break
        finally:
            model.client.close()
    probe.save_new(run / "terminal.json", {"stop": stop})
    report = inspect(plan, states, directory)
    probe.save_new(run / "summary.json", report)
    return report


def inspect(plan, states, directory):
    run = directory / "batch"
    binding = probe.content_hash(plan)
    claim = json.loads((run/"claim.json").read_bytes())
    probe.check(claim["plan_identity"] == binding and claim["plan_sha256"] == probe.digest(directory/"plan.json")
                and claim["scope"] == plan["scope"], "claim binding changed")
    if plan["scope"] == "live":
        probe.check(probe.digest(directory/"authorization.json") == claim["authorization_sha256"], "approval changed")
    with closing(sqlite3.connect((run/"requests.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        owner, = db.execute("select * from owner")
        probe.check(tuple(owner) == (VERSION+":"+plan["scope"], binding), "foreign ledger")
        limits, = db.execute("select detail from events where state='run_limits_bound'")
        probe.check(json.loads(limits[0]) == plan["limits"], "ledger budget drift")
        probe.check(not db.execute("select 1 from cache_uses limit 1").fetchone(), "unexpected cached completion")
        ledger = list(db.execute("select a.*,e.detail from attempts a join events e using(attempt_id) "
                                 "where e.state='prepared' order by e.seq"))
        probe.check(len(ledger) == db.execute("select count(*) from attempts").fetchone()[0] <= 39, "extra attempts")
    rows, provider_ids, values_by_key = [], set(), {}
    known = reserved = cached = 0
    for d in plan["draws"]:
        out = dict(index=d["index"], key=d["key"], arm=d["arm"], state="not_started")
        rows.append(out)
        if d["index"] >= len(ledger):
            continue
        r = ledger[d["index"]]
        if r["response"] is not None:
            probe.check(hashlib.sha256(r["response"].encode()).hexdigest() == r["response_sha256"], "raw response drift")
            raw_usage = json.loads(r["response"])["provider_response"]["raw_response"].get("usage")
            probe.check(normalize_usage(raw_usage) == (json.loads(r["usage"]) if r["usage"] else None),
                        "ledger usage not supported by raw response")
        scope = json.loads(r["detail"])["request_scope"]
        probe.check(scope == dict(plan=binding, index=d["index"], key=d["key"], arm=d["arm"]) and
                    probe.content_hash(json.loads(r["request"])) == d["request_sha256"] and
                    r["reservation"] == d["reservation"] and r["phase"] == d["phase"], "draw identity drift")
        out.update(state=r["state"], attempt_id=r["attempt_id"])
        if r["usage_status"] == "known":
            usage = json.loads(r["usage"])
            known += usage["total_tokens"]
            cached += usage["cached_tokens"]
        else:
            reserved += r["reservation"]
        if r["state"] == "parsed":
            _, identity, obs, values = states[d["key"]]
            pid, bias = response(r, identity)
            probe.check(pid not in provider_ids, "nonindependent provider response")
            provider_ids.add(pid)
            accel = probe.controller(obs, values, bias=bias)["final_accel_mps2"]
            out.update(provider_id=pid, bias=bias, accel=accel)
            values_by_key.setdefault(d["key"], {})[d["arm"]] = (bias, accel)
    contrasts = []
    for d in plan["draws"]:
        if d["arm"] != "repeat":
            continue
        outcomes = values_by_key.get(d["key"], {})
        case = dict(unit=d["unit"], phase=d["phase"], key=d["key"])
        for name, a, b in [("on_minus_off", "on", "off"), ("repeat_minus_original", "repeat", d["condition"])]:
            case[name] = (dict(bias=outcomes[a][0]-outcomes[b][0], accel=outcomes[a][1]-outcomes[b][1])
                          if a in outcomes and b in outcomes else None)
        contrasts.append(case)
    terminal = run / "terminal.json"
    status = ("no_terminal_record" if not terminal.exists() else
              "complete" if len(provider_ids) == len(rows) and json.loads(terminal.read_bytes())["stop"] is None else "stopped")
    units = []
    for unit in sorted({d["unit"] for d in plan["draws"]}):
        scores = [c for c in contrasts if c["unit"] == unit]
        sums = dict(unit=unit, planned_cases=len(scores))
        for k in ("on_minus_off", "repeat_minus_original"):
            observed = [c[k] for c in scores if c[k] is not None]
            sums[k] = dict(observed=len(observed), mean_abs={
                field: sum(abs(v[field]) for v in observed)/len(observed) if observed else None
                for field in ("bias", "accel")})
        units.append(sums)
    return dict(scope=plan["scope"], plan_sha256=probe.digest(directory/"plan.json"), status=status,
                ledger_attempts=len(ledger), parsed=len(provider_ids), known_tokens=known, reserved_tokens=reserved,
                unresolved=sum(r["state"] in ("unknown","dispatch_started","prepared") for r in ledger),
                invalid_responses=sum(r["state"] == "invalid_response" for r in ledger),
                cached_input_tokens=cached, not_started=len(rows)-len(ledger), external_dispatches=0 if
                plan["scope"] == "mock" else sum(r["state"] != "prepared" for r in ledger),
                draws=rows, contrasts=contrasts, units=units, unavailable=plan["unavailable"])


def mock_handler(plan, scenario):
    calls = []
    def handler(request):
        i = len(calls)
        d = plan["draws"][i]
        probe.check(request.method == "POST" and str(request.url) == G6_BASE_URL+"/chat/completions"
                    and probe.content_hash(json.loads(request.content)) == d["request_sha256"], "mock wire mismatch")
        calls.append(d["index"])
        if i == 2 and scenario == "timeout":
            raise httpx.ReadTimeout("mock timeout", request=request)
        bias = .5 if d["condition"] == "on" else 0.
        if d["arm"] == "repeat":
            bias += .1
        content = json.dumps({"longitudinal_bias_mps2": 2. if scenario == "invalid" and i == 2 else bias})
        return httpx.Response(200, json=dict(id=f"mock-{i}", model=MODEL, object="chat.completion", created=1,
            choices=[dict(index=0, finish_reason="stop", message=dict(role="assistant", content=content))],
            usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15)))
    return calls, handler


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "mock", "execute", "inspect"))
    p.add_argument("--archive", required=True, type=Path)
    p.add_argument("--directory", type=Path, default=LIVE)
    p.add_argument("--scenario", choices=("complete", "timeout", "invalid"), default="complete")
    a = p.parse_args(argv)
    directory = a.directory.absolute()
    scope = "mock" if a.action == "mock" or (a.action == "inspect" and directory != LIVE) else "live"
    if (scope == "mock" and (directory.resolve() == LIVE or LIVE in directory.resolve().parents)) or (
            a.action != "mock" and a.scenario != "complete"):
        p.error("mock and live artifacts must be separate")
    plan, states = contract(a.archive, directory, scope)
    path = directory / "plan.json"
    if scope == "mock":
        scenario = json.loads(path.read_bytes())["mock_scenario"] if a.action == "inspect" else a.scenario
        probe.check(scenario in ("complete", "timeout", "invalid"), "unknown mock scenario")
        plan["mock_scenario"] = scenario
    if a.action in ("prepare", "mock"):
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        probe.save_new(path, plan)
        if a.action == "prepare":
            print("Pending explicit approval:", probe.digest(path))
            return 0
    else:
        probe.check(not path.is_symlink() and json.loads(path.read_bytes()) == plan, "plan drift")
    if a.action == "mock":
        calls, handler = mock_handler(plan, a.scenario)
        with patch.object(socket, "socket", side_effect=AssertionError("network forbidden")) as guard, patch(
                "responsivegpt.application.g6_cloud_runtime.direct_http_client",
                side_effect=lambda _: httpx.Client(transport=httpx.MockTransport(handler), trust_env=False)):
            report = _dispatch(plan, states, directory, dict(api_key="offline", base_url=G6_BASE_URL))
            guard.assert_not_called()
        probe.check(len(calls) == report["ledger_attempts"], "unexpected number of mock sends")
    elif a.action == "execute":
        approval(directory, plan)
        if (directory / "batch").exists():
            raise PermissionError("Spent or interrupted batch; inspect only")
        env = load_private_env(probe.ROOT/".env", probe.ROOT/"config/accounts.local.json")
        probe.check(env.get("PRIMARY_MODEL") == MODEL, "local model identity mismatch")
        report = _dispatch(plan, states, directory, g6_api_settings(env))
    else:
        report = inspect(plan, states, directory)
    print(json.dumps({k:v for k,v in report.items() if k not in {"draws", "contrasts", "units", "unavailable"}}))
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
