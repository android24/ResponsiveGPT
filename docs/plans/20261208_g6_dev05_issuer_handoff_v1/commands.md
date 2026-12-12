# Reproducibility

From the repository root. The exporter uses pinned public catalog inputs and checks model binding, slot order, each slot hash and frozen design/draw. `--create-once` refuses overwrite; omit it to compare without writing. No live plan directory is created.

```sh
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/plans/20261208_g6_dev05_issuer_handoff_v1/export.py --create-once
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/plans/20261208_g6_dev05_issuer_handoff_v1/export.py
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import json,runpy,sys;from pathlib import Path;from datetime import datetime;from zoneinfo import ZoneInfo;from scripts.audit_g6_dev05_evaluator_handoff import guard;from scripts.g6_dev05_production_handoff import deployment_key;sys.addaudithook(guard);v=runpy.run_path("docs/verification/20261208_g6_dev05_pilot_admission_review_v1/review.py");e=json.loads(Path("docs/plans/20261028_execution/evidence/DEV-05.json").read_bytes());w=json.loads(v["pinned"](e["start_window_v1"]));p=json.loads(v["pinned"](e["funding_preference_v1"]));now=datetime.now(ZoneInfo("Asia/Shanghai"));markers=v["book_markers"]();anchor=(Path("/etc").resolve()/"responsivegpt"/"dev05-authority.pub");print(json.dumps(dict(as_of=now.isoformat(timespec="seconds"),canonical_public_anchor=str(anchor),installed_public_anchor_exists=anchor.exists(),local_runs_money_marker_names=markers,registered_start=w["machine_window"]["start"],registered_end=w["machine_window"]["end"],expired=now>datetime.fromisoformat(w["machine_window"]["end"]),registered_active_authorization=w["active_batch_authorization"],budget_preference=p["selected_option"],preferred_caps_usd=p["preferred_caps_usd"],live_caps_usd=p["live_caps_usd"],account_contacted=False),indent=2))'
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
shasum -a 256 -c docs/plans/20261208_g6_dev05_issuer_handoff_v1/SHA256SUMS
git diff --check
```

Creation and read-only reconstruction returned identical plan SHA-256 `8d019c46b18d233edeed586df5334aaca2c50713d81bf51b83e922c94f4f28bf`, code contract SHA-256 `6c762b0570e9bb62e9ec08911d47863bb5fbcf02c6a3a3c231ab68dbf830c680`. The read-only deployment audit is as-of, not expected to remain unchanged after real installation. No fixtures, study runs, external calls, account checks or formal tests were started.
