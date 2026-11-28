"""Actual CLI, CSV adapters, builder, services and logs; only external I/O replaced."""

import csv
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.infrastructure.atomic_io import append_json_record
from responsivegpt.infrastructure.profile_repo import default_profile
from responsivegpt.interface import run_ablation as cli
from responsivegpt.interface.experiment_builder import build_experiment_context


def make_inputs(root, *, frames=300, user_id="A", schedule=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    profiles = root / "profiles"
    profiles.mkdir(exist_ok=True)
    profile = default_profile()
    profile["user_id"] = user_id
    (profiles / "balanced.json").write_text(json.dumps(profile))
    episodes = []
    for index, start in enumerate(range(0, frames, 300)):
        count = min(300, frames - start)
        name = f"clip_{count}.csv"
        path = root / name
        if not path.exists():
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(
                    stream,
                    fieldnames=["frame", "role", "x", "y", "vx", "vy", "frame_rate_hz"],
                )
                writer.writeheader()
                for frame in range(count):
                    for role, x, speed in [("ego", 0, 20), ("other", 40, 20)]:
                        writer.writerow(
                            dict(
                                frame=frame,
                                role=role,
                                x=x,
                                y=0,
                                vx=speed,
                                vy=0,
                                frame_rate_hz=5,
                            )
                        )
        episodes.append(
            dict(
                recordingId=index,
                egoId=1,
                otherId=2,
                clipPath=name,
                eventType="following",
                minTTC=1,
                minTHW=2,
            )
        )
    with (root / "events.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(episodes[0]))
        writer.writeheader()
        writer.writerows(episodes)
    if schedule is not None:
        (root / "feedback.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in schedule)
        )


def run_runtime(
    root, *, user_id="A", stride=50, planning_interval=50, fault=None, extra=()
):
    root = Path(root)
    argv = [
        "run",
        "--dataset",
        "highd",
        "--mode",
        "episode",
        "--summary_csv",
        str(root / "events.csv"),
        "--sequence_root",
        str(root),
        "--profiles_dir",
        str(root / "profiles"),
        "--profile_name",
        "balanced",
        "--resume_run_dir",
        str(root / "run"),
        "--user_id",
        user_id,
        "--use_trigger",
        "0",
        "--use_profile_learner",
        "0",
        "--use_retriever",
        "1",
        "--use_planning_thread",
        "1",
        "--planning_mode",
        "interval",
        "--planning_interval",
        str(planning_interval),
        "--planning_min_gap",
        "1",
        "--llm_policy",
        "stride",
        "--llm_stride",
        str(stride),
        "--feedback",
        "",
        "--source_frame_rate_hz",
        "5",
        "--history_window",
        "64",
        "--planning_max_history",
        "64",
        "--rag_top_k",
        "4",
        *extra,
    ]
    captured = []

    def build(args):
        ctx = build_experiment_context(args)
        model = ctx["service"].llm
        if fault:
            ctx["logger"].ledger.fault = fault

        def provider(**kwargs):
            phase = model._usage_context
            append_json_record(
                root / "provider_calls.jsonl",
                {
                    "kind": "chat",
                    "context": phase,
                    "request_scope": model.request_scope,
                    "scope_hash": model.call_identity()["scope_hash"],
                    "request_hash": hashlib.sha256(
                        json.dumps(kwargs, sort_keys=True).encode()
                    ).hexdigest(),
                },
            )
            if phase == "planning":
                answer = {
                    "risk_forecast": {"risk_level": "low", "time_horizon_s": 2},
                    "recommended_strategy": {"strategy": "yield"},
                    "confidence": 0.8,
                    "staleness_control": {"valid_for_frames": 50},
                    "diagnostics": {"fallback": False},
                }
            else:
                answer = {
                    "risk_level": "low",
                    "is_potential_violation": False,
                    "confidence": 0.8,
                    "recommended_action": "maintain",
                    "reason": "offline transport fixture",
                    "used_evidence_ids": [],
                    "evidence_support_level": "none",
                }
            return SimpleNamespace(
                usage=SimpleNamespace(
                    prompt_tokens=6, completion_tokens=4, total_tokens=10
                ),
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))
                ],
            )

        model.client = SimpleNamespace(
            base_url="https://fixture.invalid",
            chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
        )
        captured.append(ctx)
        return ctx

    def embedding(_session, url, **kwargs):
        text = kwargs["json"]["prompt"]
        append_json_record(
            root / "provider_calls.jsonl",
            {
                "kind": "embedding",
                "request_hash": hashlib.sha256(text.encode()).hexdigest(),
            },
        )
        return SimpleNamespace(
            text=json.dumps({"embedding": [3.0, 4.0, 1.0], "prompt_eval_count": 2}),
            raise_for_status=lambda: None,
        )

    with patch.object(sys, "argv", argv), patch.object(
        cli, "build_experiment_context", side_effect=build
    ), patch(
        "responsivegpt.interface.experiment_builder.load_private_env",
        return_value={
            "JIEKOU_API_KEY": "synthetic-only",
            "JIEKOU_BASE_URL": "https://fixture.invalid",
            "FALLBACK_MODEL": "",
            "LLM_MAX_RETRIES": "0",
        },
    ), patch(
        "requests.Session.post", new=embedding
    ):
        cli.main()
    return captured[0]


def feedback(
    feedback_id="temp",
    *,
    user_id="A",
    scope="temporary",
    arrived=1.2,
    expiry=2.2,
    **changes,
):
    event = dict(
        schema_version="responsivegpt_contracts_v1",
        feedback_id=feedback_id,
        user_id=user_id,
        target_decision_id="event:0:frame:0",
        observed_at_time_s=1.0,
        arrived_at_time_s=arrived,
        source="controlled_simulation",
        kind="explicit_preference",
        scope=scope,
        dimension="following_margin_s",
        direction=1,
        expires_at_time_s=expiry if scope == "temporary" else None,
        raw_text="controlled visible direction",
    )
    event.update(changes)
    return {"event_index": 0, "feedback": event}
