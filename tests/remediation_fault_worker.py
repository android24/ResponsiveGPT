"""Abrupt-exit subprocess fixture; all transports are local deterministic fakes."""

import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace


def deny(*a, **k):
    raise AssertionError("worker network is disabled")


socket.socket.connect = deny
socket.socket.connect_ex = deny
socket.create_connection = deny

from responsivegpt.evaluation.run_logger import RunLogger
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
from responsivegpt.infrastructure.atomic_io import atomic_json, append_json_record

root, stage = Path(sys.argv[1]), sys.argv[2]
root.mkdir(parents=True, exist_ok=True)


def fault(at):
    if at == stage:
        os._exit(81)


if stage == "pipeline_response_recorded":
    from remediation_pipeline_fixture import run_cli

    run_cli(root, fault=lambda at: os._exit(81) if at == "response_recorded" else None)
    raise SystemExit(0)

if stage == "serialization_10000":
    import json
    import resource
    from responsivegpt.evaluation.frame_record_schema import (
        FrameRecord,
        write_frame_record,
    )

    path = root / "frames.csv"
    for i in range(10000):
        write_frame_record(
            path,
            FrameRecord.from_values(
                event_index=0,
                frame_index=i,
                vrus_present=None,
                decision_source="dry_run",
                execution_mode="dry_run",
            ),
        )
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_bytes = peak if sys.platform == "darwin" else peak * 1024
    atomic_json(
        root / "resource_observation.json",
        {
            "rows": 10000,
            "rss_bytes": rss_bytes,
            "output_bytes": path.stat().st_size,
            "scope": "named frame serializer only; full runner/snapshot resource verification remains W5/W7",
        },
    )
    raise SystemExit(0)

if stage == "parallel_ledger":
    import json
    from unittest.mock import patch

    with patch("responsivegpt.evaluation.run_logger.datetime") as frozen:
        frozen.now.return_value.strftime.return_value = "20000101_000000"
        logger = RunLogger(runs_root=str(root), tag="same")
    ledger = logger.ledger
    row = ledger.prepare(
        logical_key="unique-decision",
        context="reactive",
        phase="fixture",
        identity={"kind": "fixture"},
        request={"owner": logger.run_id},
        reservation=50,
        model="fixture",
    )
    ledger.dispatch(row["attempt_id"])
    ledger.record_response(
        row["attempt_id"],
        {"owner": logger.run_id},
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2),
    )
    ledger.mark(row["attempt_id"], "parsed")
    print(json.dumps({"run_dir": logger.run_dir, "run_id": logger.run_id}))
    logger.close()
    raise SystemExit(0)

if stage.startswith("atomic_"):
    atomic_json(
        root / "profile.json",
        {"global": {"risk_sensitivity": 0.8}},
        fault=lambda at: fault("atomic_" + at),
    )
    raise SystemExit(0)

logger = RunLogger(run_dir=str(root / "run"), identity={"method": "fault_fixture_v1"})
logger.ledger.fault = fault
llm = JiekouChatModel(
    "fake",
    "https://fixture.invalid",
    max_retries=2,
    cache_enabled=False,
    request_ledger=logger.ledger,
)
llm.set_request_scope(event_index=0, frame_index=0)


def provider(**kw):
    append_json_record(root / "provider_calls.jsonl", {"dispatched": True})
    fault("provider_returned")
    return SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=6, completion_tokens=4, total_tokens=10),
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))],
    )


llm.client = SimpleNamespace(
    base_url="https://fixture.invalid",
    chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
)
with llm.usage_context("reactive"):
    result = llm.complete_json("system", "user")
fault("before_business_commit")
atomic_json(root / "business.json", result)
fault("after_business_commit")
logger.close()
