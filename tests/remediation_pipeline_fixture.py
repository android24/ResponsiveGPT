"""Real CLI/builder/runner/service with only input adapters and provider faked."""

import contextlib
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.domain.models import SceneState
from responsivegpt.infrastructure.profile_repo import default_profile
from responsivegpt.infrastructure.atomic_io import append_json_record
from responsivegpt.interface import run_ablation as cli
from responsivegpt.interface.experiment_builder import build_experiment_context


def run_cli(root, *, mode="normal", invalid=False, fault=None, missing_metrics=False):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    profiles = root / "profiles"
    profiles.mkdir(exist_ok=True)
    (profiles / "balanced.json").write_text(json.dumps(default_profile()))
    summary = root / "events.csv"
    summary.write_text("recordingId,minTTC,clipPath\n0,1,clip.csv\n")
    (root / "clip.csv").write_text("frame\n0\n1\n")
    rows = [{"recordingId": 0, "minTTC": "1"}]
    adapter = SimpleNamespace(
        iter_rows=lambda: iter(rows), row_metadata=lambda r: dict(r)
    )
    scenes = [
        SceneState(
            "highD", 20, 50, False, 9999, "none", None, frame_index=i, lead_speed_mps=20
        )
        for i in range(2)
    ]
    if missing_metrics:
        scenes = [
            SceneState(
                "highD",
                None,
                None,
                None,
                None,
                "unknown",
                None,
                frame_index=i,
                frame_rate_hz=5,
            )
            for i in range(2)
        ]
    sequence = SimpleNamespace(
        iter_scenes=lambda: iter(scenes), validate_schema=lambda: None
    )
    argv = [
        "run",
        "--dataset",
        "highd",
        "--mode",
        "episode",
        "--summary_csv",
        str(summary),
        "--sequence_root",
        str(root),
        "--profiles_dir",
        str(profiles),
        "--profile_name",
        "balanced",
        "--resume_run_dir",
        str(root / "run"),
        "--use_retriever",
        "0",
        "--use_trigger",
        "0",
        "--use_profile_learner",
        "0",
        "--use_planning_thread",
        "0",
        "--llm_policy",
        "stride",
        "--llm_stride",
        "1",
        "--disable_llm_cache",
        "1",
    ]
    if mode != "normal":
        argv.extend(["--" + mode, "1"])
    identity_before = []

    def capture(args):
        ctx = build_experiment_context(args)
        identity_before.append(Path(ctx["runtime_profile_path"]).read_bytes())
        if fault:
            ctx["logger"].ledger.fault = fault

        def provider(**kwargs):
            append_json_record(
                root / "provider_calls.jsonl", {"request": len(kwargs["messages"])}
            )
            answer = (
                {}
                if invalid
                else {
                    "risk_level": "low",
                    "is_potential_violation": False,
                    "confidence": 0.8,
                    "reason": "fixture visible gap",
                    "recommended_action": "maintain",
                    "warning": "",
                    "used_evidence_ids": [],
                    "evidence_support_level": "none",
                }
            )
            return SimpleNamespace(
                usage=SimpleNamespace(
                    prompt_tokens=6, completion_tokens=4, total_tokens=10
                ),
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))
                ],
            )

        ctx["service"].llm.client = SimpleNamespace(
            base_url="https://fixture.invalid",
            chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
        )
        return ctx

    with patch.object(sys, "argv", argv), patch.object(
        cli, "build_experiment_context", side_effect=capture
    ), patch(
        "responsivegpt.interface.experiment_builder.load_private_env",
        return_value={
            "JIEKOU_API_KEY": "synthetic-fixture",
            "JIEKOU_BASE_URL": "https://fixture.invalid",
            "FALLBACK_MODEL": "",
            "LLM_MAX_RETRIES": "0",
        },
    ), patch(
        "responsivegpt.interface.runner_core.build_event_adapter", return_value=adapter
    ), patch(
        "responsivegpt.interface.runner_core.build_sequence_adapter",
        return_value=(sequence, str(root / "clip.csv"), None),
    ), patch(
        "responsivegpt.interface.runner_core.TriggerPlotter"
    ), contextlib.redirect_stdout(
        io.StringIO()
    ):
        cli.main()
    return identity_before[0]
