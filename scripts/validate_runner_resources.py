"""Four independent offline runner processes, declared bounds and safe recovery."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from responsivegpt.experiments.validate_runs import validate_run_dir


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def run(output, *, smoke=False):
    output.mkdir(parents=True, exist_ok=False)
    contract_path = (
        ROOT / "docs/plans/20261028_execution/contracts/20261107_w0_v1/parameters.json"
    )
    contract = json.loads(contract_path.read_text())
    resources = contract["resources"]
    frames = 300 if smoke else contract["simulation"]["max_run_frames"]
    start = output / "start"
    handles = []
    processes = {}
    observations = []
    resumed = False
    peaks = {}
    overlap = 0
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(ROOT / "src"),
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": str(output / "matplotlib"),
    }
    worker = ROOT / "tests/remediation_runtime_worker.py"
    manifest = {
        "scope": "selected-route engineering reliability only",
        "smoke_only": smoke,
        "frames_per_run": frames,
        "independent_concurrent_runs": resources["independent_concurrent_runs"],
        "distinct_simulated_subjects": resources["users_per_validation_run"],
        "assignment": "Two visible subject IDs across four independently owned complete runs (A/B/A/B), each at the declared maximum; validation batch is not a shared mutable user session.",
        "contract": {"path": str(contract_path), "sha256": sha(contract_path)},
        "network": "sockets denied in every worker, deterministic local transports only",
        "source_sha256": {
            str(p.relative_to(ROOT)): sha(p)
            for pattern in ("src/**/*.py", "tests/*.py", "scripts/*.py")
            for p in sorted(ROOT.glob(pattern))
        },
    }
    save(output / "validation-manifest.json", manifest)

    def launch(index, resume=False):
        root = output / f"run_{index}"
        root.mkdir(exist_ok=True)
        log = (root / ("resume.log" if resume else "run.log")).open("w")
        handles.append(log)
        cmd = [
            sys.executable,
            str(worker),
            "--root",
            str(root),
            "--frames",
            str(frames),
            "--user-id",
            "A" if index % 2 == 0 else "B",
            "--start-file",
            str(start),
        ]
        if index == 0 and not resume:
            cmd += ["--fault-after", "3" if smoke else "25"]
        proc = subprocess.Popen(
            cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
        )
        observations.append(
            {
                "index": index,
                "resume": resume,
                "pid": proc.pid,
                "command": cmd,
                "log": str(log.name),
                "started_at": time.time(),
            }
        )
        return proc

    try:
        for index in range(4):
            processes[index] = launch(index)
        deadline = time.monotonic() + 180
        while not all((output / f"run_{i}/ready.json").exists() for i in range(4)):
            if any(p.poll() is not None for p in processes.values()):
                raise RuntimeError("Worker failed before start barrier")
            if time.monotonic() > deadline:
                raise RuntimeError("Start barrier timed out")
            time.sleep(0.2)
        start.write_text("all four workers ready\n")
        last_print = 0
        while processes:
            live = 0
            for index, proc in list(processes.items()):
                code = proc.poll()
                if code is None:
                    live += 1
                    try:
                        rss = psutil.Process(proc.pid).memory_info().rss
                    except psutil.NoSuchProcess:
                        rss = 0
                    peaks[index] = max(peaks.get(index, 0), rss)
                    if rss > resources["max_rss_mib_per_run"] * 1024**2:
                        raise RuntimeError(
                            f"Worker {index} RSS {rss} exceeded frozen bound"
                        )
                elif index == 0 and code == 81 and not resumed:
                    # Only a fully persisted response is replayable. Never
                    # resume prepared/dispatched or provider-usage-unknown work.
                    db = sqlite3.connect(
                        "file:"
                        + str(output / "run_0/run/requests.sqlite")
                        + "?mode=ro",
                        uri=True,
                    )
                    unknown = db.execute(
                        "SELECT count(*) FROM attempts WHERE state IN ('prepared','dispatch_started','unknown') OR usage_status!='known'"
                    ).fetchone()[0]
                    db.close()
                    if unknown:
                        raise RuntimeError("Fault is unresolved; recovery prohibited")
                    observations.append(
                        {
                            "index": 0,
                            "fault_exit_code": 81,
                            "recovery_eligibility": "all attempts have persisted response/terminal state; no unresolved dispatch",
                        }
                    )
                    processes[index] = launch(index, True)
                    resumed = True
                else:
                    observations.append(
                        {
                            "index": index,
                            "pid": proc.pid,
                            "exit_code": code,
                            "finished_at": time.time(),
                        }
                    )
                    del processes[index]
                    if code:
                        raise RuntimeError(f"Worker {index} failed: {code}")
            overlap = max(overlap, live)
            if time.monotonic() - last_print >= 10:
                sample = {
                    "observed_at_wall_s": time.time(),
                    "active_pids": {
                        str(i): p.pid for i, p in processes.items() if p.poll() is None
                    },
                    "running": len(processes),
                    "max_concurrent_observed": overlap,
                    "rss_peak_bytes": dict(peaks),
                    "fault_resumed": resumed,
                }
                with (output / "monitor.jsonl").open("a") as stream:
                    stream.write(json.dumps(sample, sort_keys=True) + "\n")
                print(
                    json.dumps(sample),
                    flush=True,
                )
                last_print = time.monotonic()
            time.sleep(0.5)
        assert overlap == 4 and resumed
        reviews = []
        for index in range(4):
            root = output / f"run_{index}"
            run_dir = root / "run"
            result = validate_run_dir(run_dir)
            assert result["execution_valid"], result
            summary = json.loads((run_dir / "summary.json").read_text())
            assert (
                summary["total_frames"]
                == summary["runtime_resources"]["source_frames"]
                == frames
            )
            assert (
                summary["technical_complete"]
                and not summary["evaluation_valid"]
                and not summary["claim_supported"]
            )
            assert (
                summary["runtime_resources"]["history_peak"]
                <= resources["history_frames"]
            )
            cache = summary["runtime_resources"]["cache"]
            assert cache["peak_entries"] <= resources["cache_entries_per_run"]
            assert (
                sum(1 for _ in (run_dir / "private_cache_v1").rglob("*.json"))
                <= resources["cache_entries_per_run"]
            )
            if not smoke:
                assert (
                    cache["evictions"] > 0
                    and summary["runtime_resources"]["history_peak"] == 64
                )
            calls = [
                json.loads(line)
                for line in (root / "provider_calls.jsonl").read_text().splitlines()
            ]
            db = sqlite3.connect(
                "file:" + str(run_dir / "requests.sqlite") + "?mode=ro", uri=True
            )
            db.row_factory = sqlite3.Row
            attempts = [dict(r) for r in db.execute("SELECT * FROM attempts")]
            db.close()
            assert len(calls) == len(attempts), (index, len(calls), len(attempts))
            for row in attempts:
                assert (
                    row["response"]
                    and sha_text(row["response"]) == row["response_sha256"]
                )
                assert row["state"] not in ("prepared", "dispatch_started", "unknown")
            assert {"reactive", "planning", "retrieval"} <= set(
                row["context"] for row in attempts
            )
            trace = [
                json.loads(line)
                for line in (run_dir / "temporal_trace.jsonl").read_text().splitlines()
            ]
            assert len(trace) == frames and all(
                max(r["runtime_history_lengths"].values()) <= 64 for r in trace
            )
            assert all(r["user_id"] == ("A" if index % 2 == 0 else "B") for r in trace)
            observed = json.loads((root / "resource_observation.json").read_text())
            assert observed["rss_bytes"] <= resources["max_rss_mib_per_run"] * 1024**2
            assert (
                observed["output_bytes"]
                <= resources["max_raw_output_mib_per_run"] * 1024**2
            )
            assert (
                observed["blocked_socket_attempts"]
                == observed["real_network_calls"]
                == 0
            )
            reviews.append(
                {
                    "index": index,
                    "run_dir": str(run_dir),
                    "frames": frames,
                    "user_id": observed["user_id"],
                    "rss_bytes": observed["rss_bytes"],
                    "output_bytes": observed["output_bytes"],
                    "history_peak": summary["runtime_resources"]["history_peak"],
                    "cache": cache,
                    "attempts": len(attempts),
                    "contexts": dict(Counter(row["context"] for row in attempts)),
                    "raw_response_hashes_verified": len(attempts),
                    "frame_trace_rows": len(trace),
                    "validator": result,
                    "qualification": {
                        k: summary[k]
                        for k in (
                            "technical_complete",
                            "evaluation_valid",
                            "claim_supported",
                        )
                    },
                }
            )
        # Already complete recovery must not dispatch any additional request.
        old = (output / "run_0/provider_calls.jsonl").read_bytes()
        log = (output / "run_0/completed-resume.log").open("w")
        handles.append(log)
        cmd = [
            sys.executable,
            str(worker),
            "--root",
            str(output / "run_0"),
            "--frames",
            str(frames),
            "--user-id",
            "A",
            "--start-file",
            str(start),
            "--observation",
            "completed_resume_resource.json",
        ]
        proc = subprocess.Popen(
            cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
        )
        while proc.poll() is None:
            try:
                resume_rss = psutil.Process(proc.pid).memory_info().rss
            except psutil.NoSuchProcess:
                resume_rss = 0
            if resume_rss > resources["max_rss_mib_per_run"] * 1024**2:
                proc.terminate()
                proc.wait()
                raise RuntimeError(
                    f"Complete resume RSS {resume_rss} exceeded frozen bound"
                )
            time.sleep(0.5)
        assert (
            proc.returncode == 0
            and old == (output / "run_0/provider_calls.jsonl").read_bytes()
        )
        complete_resource = json.loads(
            (output / "run_0/completed_resume_resource.json").read_text()
        )
        assert (
            complete_resource["rss_bytes"] <= resources["max_rss_mib_per_run"] * 1024**2
        )
        assert (
            complete_resource["output_bytes"]
            <= resources["max_raw_output_mib_per_run"] * 1024**2
        )
        save(
            output / "result.json",
            {
                "result": "SMOKE_PASS" if smoke else "PASS",
                "command": sys.argv,
                "manifest_sha256": sha(output / "validation-manifest.json"),
                "concurrent_observed": overlap,
                "process_observations": observations,
                "runs": reviews,
                "complete_resume_added_provider_calls": 0,
                "failed_attempts_preserved": True,
                "code_unchanged_during_run": all(
                    sha(ROOT / p) == h for p, h in manifest["source_sha256"].items()
                ),
            },
        )
        print(
            json.dumps(
                {
                    "result": "SMOKE_PASS" if smoke else "PASS",
                    "runs": 4,
                    "frames_per_run": frames,
                    "max_concurrent": overlap,
                    "complete_resume_added_provider_calls": 0,
                }
            ),
            flush=True,
        )
    except BaseException as exc:
        save(
            output / "failure.json",
            {
                "error_class": type(exc).__name__,
                "error": str(exc),
                "rss_peaks": peaks,
                "process_observations": observations,
                "source_manifest_sha256": sha(output / "validation-manifest.json"),
            },
        )
        for proc in processes.values():
            if proc.poll() is None:
                proc.terminate()
        raise
    finally:
        for handle in handles:
            handle.close()


def sha_text(value):
    return hashlib.sha256(value.encode()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    run(args.output_dir.resolve(), smoke=args.smoke)
