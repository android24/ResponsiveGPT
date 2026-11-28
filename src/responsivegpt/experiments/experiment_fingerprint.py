import csv
import hashlib
import importlib.metadata
import json
import platform
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from .selection_manifest import SelectionConfig, census_candidates


METHOD_VERSION = "responsivegpt_replay_w4_v35"
PROJECT_ROOT = Path(__file__).resolve().parents[3]

METHOD_GLOBS = [
    "config/dilu_native_substitution_v1.json",
    "config/action_backbone_*.json",
    "src/responsivegpt/application/dilu_upstream_prompts.json",
    "src/responsivegpt/application/**/*.py",
    "src/responsivegpt/domain/**/*.py",
    "src/responsivegpt/rag/**/*.py",
    "src/responsivegpt/evaluation/**/*.py",
    "src/responsivegpt/infrastructure/*.py",
    "src/responsivegpt/interface/runner_core.py",
    "src/responsivegpt/interface/llm_call_policy.py",
    "src/responsivegpt/interface/experiment_builder.py",
    "src/responsivegpt/interface/run_ablation.py",
    "src/responsivegpt/interface/adapters/**/*.py",
    "src/responsivegpt/experiments/config_loader.py",
    "src/responsivegpt/experiments/dataset_registry.py",
    "src/responsivegpt/experiments/experiment_fingerprint.py",
    "src/responsivegpt/experiments/experiment_matrix.py",
    "src/responsivegpt/experiments/io_utils.py",
    "src/responsivegpt/experiments/job_spec.py",
    "src/responsivegpt/experiments/selection_manifest.py",
    "src/responsivegpt/experiments/aggregation_identity.py",
    "src/responsivegpt/experiments/run_matrix.py",
    "src/responsivegpt/experiments/stratified_sampler.py",
    "src/responsivegpt/experiments/train_simple_risk_model.py",
    "src/responsivegpt/experiments/train_grouped_risk_model.py",
    "src/responsivegpt/experiments/prepare_baseline_features.py",
    "src/responsivegpt/experiments/baseline_supervision.py",
    "src/responsivegpt/experiments/fetch_dilu_reference.py",
    "src/responsivegpt/experiments/verify_dilu_reference.py",
    "src/responsivegpt/experiments/verify_dilu_legacy.py",
    "src/responsivegpt/experiments/run_dilu_native.py",
    "src/responsivegpt/experiments/import_dilu_seed.py",
    "src/responsivegpt/experiments/export_dilu_memory.py",
    "src/responsivegpt/experiments/build_dilu_memory.py",
    "src/responsivegpt/experiments/run_dilu_closed_loop.py",
    "src/responsivegpt/experiments/prepare_action_annotations.py",
    "src/responsivegpt/experiments/export_action_predictions.py",
    "src/responsivegpt/experiments/action_pilot.py",
    "src/responsivegpt/experiments/backbone_profiles.py",
    "src/responsivegpt/experiments/probe_action_backbone.py",
    "src/responsivegpt/experiments/annotation_progress.py",
]


def _file_sha256(path: str | Path) -> str:
    path = Path(path)
    if not path.exists() or not path.is_file():
        return ""
    stat = path.stat()
    return _cached_file_sha256(str(path.resolve()), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)


@lru_cache(maxsize=8192)
def _cached_file_sha256(path: str, mtime_ns: int, ctime_ns: int, size: int) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_json_sha256(value) -> str:
    canonical = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _json_file_canonical_sha256(path: str | Path) -> str:
    path = Path(path)
    if not path.exists() or not path.is_file():
        return ""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    return _canonical_json_sha256(value)


def _model_environment() -> dict[str, str]:
    from ..infrastructure.account_config import load_private_env
    defaults = {
        "PRIMARY_MODEL": "gpt-5.2",
        "FALLBACK_MODEL": "gpt-4.1",
        "CHEAP_MODEL": "gpt-4o-mini",
        "JIEKOU_BASE_URL": "https://api.jiekou.ai/openai",
        "OLLAMA_BASE_URL": "http://localhost:11434",
        "OLLAMA_EMBED_MODEL": "nomic-embed-text",
        "KB_DIR": "",
        "LLM_MAX_COMPLETION_TOKENS": "2048",
        "LLM_TIMEOUT_S": "120",
        "LLM_MAX_RETRIES": "1",
        "LLM_TRANSPORT": "openai_chat",
        "ANTHROPIC_BASE_URL": "",
    }
    env = load_private_env(PROJECT_ROOT / ".env", PROJECT_ROOT / "config/accounts.local.json")
    # Match the runtime's account precedence while excluding every secret key.
    return {key: env.get(key, value) for key, value in defaults.items()}


def _project_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _display_path(path: Path) -> str:
    return (
        str(path.relative_to(PROJECT_ROOT))
        if path.is_relative_to(PROJECT_ROOT)
        else str(path)
    )


def _resolve_sequence_path(root: Path, ref: str) -> Path:
    ref_path = Path(str(ref).replace("\\", "/"))
    if ref_path.is_absolute():
        return ref_path
    candidates = [root / ref_path]
    if len(ref_path.parts) > 1:
        candidates.append(root.joinpath(*ref_path.parts[1:]))
    candidates.append(root / ref_path.name)
    return next((path for path in candidates if path.exists()), candidates[0])


def _selected_sequence_rows(rows: list[dict], job: dict) -> list[dict]:
    extra_args = job.get("extra_args", {}) or {}
    cfg = SelectionConfig.from_mapping({**extra_args, "limit":job.get("limit",0)})
    profile_protocol_enabled = bool(
        int(extra_args.get("profile_protocol_enabled", 0) or 0)
    )
    return [rows[i] for i in cfg.indices(len(rows),apply_limit=not profile_protocol_enabled)]


def _sequence_hashes(job: dict) -> dict[str, str]:
    summary_path = _project_path(str(job.get("summary_csv", "")))
    root = _project_path(str(job.get("sequence_root", "")))
    if not summary_path.exists():
        return {}
    ref_field = {
        "highd": "clipPath",
        "ind": "scene_file",
        "round": "clip_file",
    }.get(str(job.get("dataset", "")).lower())
    if not ref_field:
        return {}
    hashes = {}
    with summary_path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = _selected_sequence_rows(list(csv.DictReader(stream)), job)
        for row in rows:
            ref = row.get(ref_field)
            if not ref:
                continue
            path = _resolve_sequence_path(root, ref)
            hashes[_display_path(path)] = _file_sha256(path)
    return hashes


def _resolved_kb_dir(model_environment: dict[str, str]) -> Path | None:
    candidates = []
    configured = str(model_environment.get("KB_DIR", "") or "").strip()
    if configured:
        candidates.append(_project_path(configured))
    candidates.extend([
        PROJECT_ROOT / "src/responsivegpt/data/kb",
        PROJECT_ROOT / "data/kb",
    ])
    return next((path for path in candidates if path.is_dir()), None)


def _kb_hashes(model_environment: dict[str, str]) -> dict[str, str]:
    kb_dir = _resolved_kb_dir(model_environment)
    if kb_dir is None:
        return {}
    return {
        _display_path(path): _file_sha256(path)
        for path in sorted(kb_dir.glob("*.json"))
    }


def _method_source_hashes() -> dict[str, str]:
    paths = set()
    for pattern in METHOD_GLOBS:
        paths.update(
            path
            for path in PROJECT_ROOT.glob(pattern)
            if path.is_file() and "__pycache__" not in path.parts
        )
    return {
        str(path.relative_to(PROJECT_ROOT)): _file_sha256(path)
        for path in sorted(paths, key=lambda item: str(item))
    }


def _runtime_dependencies() -> dict:
    packages = {}
    for name in ("openai", "requests", "pandas", "matplotlib", "httpx", "tiktoken"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = "not-installed"
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "packages": packages,
        "requirements_sha256": _file_sha256(
            PROJECT_ROOT / "requirements.txt"
        ),
    }


def build_job_fingerprint(job: dict) -> dict:
    from ..application.baselines import model_artifact_sha256
    model_environment = _model_environment()
    extra_args = job.get("extra_args", {}) or {}
    profiles_dir = extra_args.get(
        "profiles_dir", "src/responsivegpt/data/profiles"
    )
    model_path = extra_args.get("baseline_model_path", "")
    selection = SelectionConfig.from_mapping({**extra_args,"limit":job.get("limit",0)})
    payload = {
        "method_version": METHOD_VERSION,
        "selection_config": asdict(selection),
        "adaptation_census_sha256": {str(p):_file_sha256(p) for p in census_candidates(job.get("summary_csv",""),job.get("dataset","")) if p.is_file()}
            if extra_args.get("profile_protocol_enabled") else {},
        "job": {
            key: value
            for key, value in job.items()
            if key not in {"job_id", "tag", "experiment_name"}
        },
        "summary_csv_sha256": _file_sha256(
            _project_path(job.get("summary_csv", ""))
        ),
        "profile_sha256": _file_sha256(
            _project_path(profiles_dir)
            / f"{job.get('profile_name', '')}.json"
        ),
        "kb_sha256": _kb_hashes(model_environment),
        "baseline_model_sha256": model_artifact_sha256(_project_path(model_path)) if model_path else "",
        "dilu_memory_sha256": _file_sha256(_project_path(extra_args["dilu_memory_path"]))
        if extra_args.get("dilu_memory_path") else "",
        "model_environment": model_environment,
        "runtime_dependencies": _runtime_dependencies(),
        "sequence_sha256": _sequence_hashes(job),
        "method_source_sha256": _method_source_hashes(),
    }
    return {
        "method_version": METHOD_VERSION,
        "fingerprint": _canonical_json_sha256(payload),
        "components": payload,
    }


def legacy_result_is_compatible(job: dict) -> bool:
    # BSSE v4 changes shared scheduling, planning, budgeting, and statistical
    # behavior. Results without an exact fingerprint cannot be mixed into the
    # current method, including historical no-RAG and naive-RAG baselines.
    return False


def fingerprint_is_compatible(
    status: dict,
    expected_fingerprint: str | None,
) -> bool:
    if not expected_fingerprint:
        return True
    observed = status.get("experiment_fingerprint")
    if observed:
        return observed == expected_fingerprint
    return legacy_result_is_compatible(status.get("job", {}))


def expected_fingerprints_for_experiment(
    experiment_dir: str | Path,
) -> dict[str, str]:
    from .experiment_matrix import expand_jobs
    from .io_utils import load_json

    experiment_dir = Path(experiment_dir)
    fingerprint_manifest = experiment_dir / "job_fingerprints.json"
    if fingerprint_manifest.exists():
        try:
            cached = load_json(fingerprint_manifest)
        except Exception:
            cached = {}
        manifest_path = experiment_dir / "job_manifest.jsonl"
        snapshot_path = experiment_dir / "config.snapshot.json"
        manifest_matches = (
            not manifest_path.exists()
            or cached.get("job_manifest_sha256")
            == _file_sha256(manifest_path)
        )
        config_matches = (
            not snapshot_path.exists()
            or cached.get("config_sha256")
            == _json_file_canonical_sha256(snapshot_path)
        )
        if (
            cached.get("method_version") == METHOD_VERSION
            and manifest_matches
            and config_matches
        ):
            fingerprints = cached.get("job_fingerprints") or {}
            if isinstance(fingerprints, dict):
                return {
                    str(job_id): str(fingerprint)
                    for job_id, fingerprint in fingerprints.items()
                    if fingerprint
                }

    snapshot = experiment_dir / "config.snapshot.json"
    if not snapshot.exists():
        return {}
    jobs = expand_jobs(load_json(snapshot))
    return {
        job.job_id: build_job_fingerprint(job.to_dict())["fingerprint"]
        for job in jobs
    }
