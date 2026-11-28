"""Explicit embedding rebuild and approval-gated training-memory promotion."""

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from ..application.dilu_memory import DiLuMemory, _vector
from ..application.dilu_protocol import UPSTREAM_COMMIT, DILU_CANDIDATE_SCHEMA, parse_action, memory_match
from ..infrastructure.dilu_embedder import make_memory_embedder
from ..infrastructure.account_config import load_private_env, compatible_api_settings
from .import_dilu_seed import write_artifact


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def embedding_request_plan(source_path, *, provider, model, max_requests, max_input_tokens):
    if provider != "openai" or model != "text-embedding-ada-002":
        raise ValueError("This bounded reference plan is specifically for Ada002")
    if max_requests <= 0 or max_input_tokens <= 0:
        raise ValueError("Explicit positive embedding request and token limits required")
    import tiktoken
    source = DiLuMemory.load(source_path)
    encoder = tiktoken.get_encoding("cl100k_base")
    rows = [{"id": e["id"], "description_sha256": hashlib.sha256(e["scenario_description"].encode()).hexdigest(),
             "input_tokens": len(encoder.encode(e["scenario_description"]))} for e in source.entries]
    requests = sum((r["input_tokens"] + 8190) // 8191 for r in rows)
    tokens = sum(r["input_tokens"] for r in rows)
    if requests > max_requests or tokens > max_input_tokens:
        raise ValueError("Source memory exceeds the proposed embedding budget")
    return {"schema_version": "dilu_embedding_request_plan_v1", "source_memory_sha256": source.artifact_sha256,
            "provider": provider, "model": model, "entries": rows, "expected_requests": requests,
            "expected_input_tokens": tokens, "max_requests": max_requests, "max_input_tokens": max_input_tokens,
            "chat_requests": 0, "automatic_retries": 0, "execution_authorized": False}


def reembed_memory(source_path, output_path, *, embedder, provider, model,
                   identity_status="rebuilt_explicitly", identity_reason=None):
    if Path(output_path).exists():
        raise FileExistsError(output_path)
    if provider not in {"openai", "ollama"} or not isinstance(model, str) or not model.strip():
        raise ValueError("An explicit supported embedding provider/model is required")
    if identity_status not in {"rebuilt_explicitly", "hypothesis_substitution"}:
        raise ValueError("Invalid rebuilt embedding identity status")
    if identity_status == "hypothesis_substitution" and (
        not isinstance(identity_reason, str) or not identity_reason.strip()
    ):
        raise ValueError("Embedding hypothesis requires an explicit identity reason")
    source = DiLuMemory.load(source_path)
    payload = source.payload
    entries = payload["entries"]
    dimension = None
    completed = []
    failure_path = Path(output_path).with_suffix(".failed.json")
    if failure_path.exists():
        raise FileExistsError("A prior failed request ledger exists; use a newly reviewed execution/output")
    try:
        for entry in entries:
            vector = list(embedder.embed(entry["scenario_description"]))
            dimension = len(vector) if dimension is None else dimension
            entry["embedding"] = _vector(vector, dimension)
            completed.append(entry["id"])
    except Exception as exc:
        write_artifact(failure_path, {
            "status": "failed", "source_memory_sha256": source.artifact_sha256,
            "provider": provider, "model": model, "completed_entry_ids": completed,
            "requests": getattr(embedder, "requests", None),
            "total_tokens": getattr(embedder, "total_tokens", None),
            "input_tokens_submitted": getattr(embedder, "input_tokens_submitted", None),
            "error_type": type(exc).__name__, "http_status": getattr(exc, "status_code", None),
            "automatic_retry": False,
        })
        raise
    payload["embedding"] = {"provider": provider, "model": model, "dimension": dimension,
                            "metric": "squared_l2", "identity_status": identity_status}
    if identity_reason:
        payload["embedding"]["identity_reason"] = identity_reason.strip()
    if getattr(embedder, "model_digest", None):
        payload["embedding"]["model_digest"] = embedder.model_digest
    if getattr(embedder, "preprocessing", None):
        payload["embedding"]["preprocessing"] = dict(embedder.preprocessing)
    payload["embedding_transform"] = {
        "parent_memory_sha256": source.artifact_sha256,
        "previous_embedding": source.embedding_spec,
        "original_vectors_preserved": False, "texts_and_actions_preserved": True,
        "requests": getattr(embedder, "requests", None),
        "total_tokens": getattr(embedder, "total_tokens", None),
        "input_tokens_submitted": getattr(embedder, "input_tokens_submitted", None),
    }
    DiLuMemory(payload).validate_embedding_identity()
    write_artifact(output_path, payload)
    return payload


def promote_memory(base_path, batch_path, approval_path, output_path, *, embedder):
    if Path(output_path).exists():
        raise FileExistsError(output_path)
    memory = DiLuMemory.load(base_path)
    memory.validate_embedding_identity()
    batch_bytes = Path(batch_path).read_bytes()
    batch = json.loads(batch_bytes)
    approval = json.loads(Path(approval_path).read_bytes())
    batch_sha = hashlib.sha256(batch_bytes).hexdigest()
    if (batch.get("schema_version") != DILU_CANDIDATE_SCHEMA
            or batch.get("upstream_commit") != UPSTREAM_COMMIT
            or batch.get("split") != "train" or batch.get("controller") != "llm"
            or batch.get("closed_loop") is not True
            or batch.get("source_memory_sha256") != memory.artifact_sha256):
        raise ValueError("Only controlled LLM training rollouts from this frozen memory can be promoted")
    if (approval.get("batch_sha256") != batch_sha
            or not isinstance(approval.get("reviewer"), str) or not approval["reviewer"].strip()):
        raise ValueError("Approval must identify the exact candidate batch and reviewer")
    candidates = batch.get("candidates", [])
    by_id = {c["candidate_id"]: c for c in candidates}
    selected = approval.get("approved_candidate_ids")
    if (len(by_id) != len(candidates) or not isinstance(selected, list) or not selected
            or any(not isinstance(k, str) for k in selected) or len(set(selected)) != len(selected)
            or set(selected) - set(by_id)):
        raise ValueError("Approval must list unique existing candidate IDs")
    # Validate every approval before the first embedding request.
    for key in selected:
        candidate = by_id[key]
        origin = candidate.get("provenance", {})
        if (origin.get("dataset") != "highway_env" or origin.get("split") != "train"
                or type(origin.get("simulation_seed")) is not int
                or origin.get("recording_id") != f"seed:{origin['simulation_seed']}"):
            raise ValueError("Missing training simulator provenance")
        if candidate.get("controlled_outcome") not in {"collision", "success"}:
            raise ValueError("Candidate has no controlled outcome")
        # Successful decisions may contain an original format-repair response.
        parsed = parse_action(candidate.get("action_repair_response") or candidate["llm_response"],
                              candidate["available_actions"])
        if candidate["controlled_outcome"] == "collision":
            if (type(candidate.get("action")) is not int
                    or candidate["action"] != candidate.get("original_action")
                    or candidate["action"] not in candidate["available_actions"]
                    or type(candidate.get("corrected_action")) is not int
                    or parsed != candidate["corrected_action"]):
                raise ValueError("Collision memory must retain original action and disclose the corrected action separately")
        elif type(candidate.get("action")) is not int or parsed != candidate["action"]:
            raise ValueError("Candidate response/action mismatch")
        for field in ("scenario_description", "human_question", "llm_response"):
            if not isinstance(candidate.get(field), str) or not candidate[field].strip():
                raise ValueError(f"Missing candidate {field}")
    payload = memory.payload
    entries = payload["entries"]
    for key in selected:
        candidate = deepcopy(by_id[key])
        normalized, matching = memory_match(entries, candidate["scenario_description"])
        candidate["scenario_description"] = normalized
        if matching is None:
            candidate["id"] = "approved:" + _digest(candidate)
            candidate["embedding"] = _vector(list(embedder.embed(candidate["scenario_description"])),
                                              memory.embedding_spec["dimension"])
        else:
            candidate["scenario_description"] = entries[matching]["scenario_description"]
            candidate["id"] = entries[matching]["id"]
            candidate["embedding"] = entries[matching]["embedding"]
            candidate["previous_provenance"] = entries[matching]["provenance"]
            candidate["provenance_history"] = [*entries[matching].get("provenance_history", []),
                                                entries[matching]["provenance"]]
            previous = entries[matching].get("previous_provenance")
            if previous and previous not in candidate["provenance_history"]:
                candidate["provenance_history"].append(previous)
        candidate["approval"] = {"reviewer": approval["reviewer"], "batch_sha256": batch_sha}
        if matching is None:
            entries.append(candidate)
        else:
            entries[matching] = candidate
    payload["promotion"] = {"parent_memory_sha256": memory.artifact_sha256,
                            "batch_sha256": batch_sha, "approved_candidate_ids": selected,
                            "reviewer": approval["reviewer"], "within_run_promotion": False}
    DiLuMemory(payload)
    write_artifact(output_path, payload)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["plan", "reembed", "promote"])
    parser.add_argument("--source_memory", required=True)
    parser.add_argument("--output_json", required=True)
    parser.add_argument("--provider", choices=["openai", "ollama"])
    parser.add_argument("--model")
    parser.add_argument("--identity_status", choices=["rebuilt_explicitly", "hypothesis_substitution"],
                        default="rebuilt_explicitly")
    parser.add_argument("--identity_reason")
    parser.add_argument("--candidate_batch")
    parser.add_argument("--approval_json")
    parser.add_argument("--allow_embedding_requests", action="store_true")
    parser.add_argument("--max_embedding_requests", type=int, default=0)
    parser.add_argument("--max_embedding_input_tokens", type=int, default=0)
    parser.add_argument("--api_backend", choices=["project", "openai"], default="project")
    args = parser.parse_args()
    if args.max_embedding_requests < 0 or args.max_embedding_input_tokens < 0:
        parser.error("Embedding budgets must be nonnegative")
    if args.operation == "plan":
        result = embedding_request_plan(args.source_memory, provider=args.provider, model=args.model,
                                        max_requests=args.max_embedding_requests,
                                        max_input_tokens=args.max_embedding_input_tokens)
        write_artifact(args.output_json, result)
        print(json.dumps({key: value for key, value in result.items() if key != "entries"}))
        return
    if not args.allow_embedding_requests:
        parser.error("Embedding requests require explicit --allow_embedding_requests")
    if args.identity_status == "hypothesis_substitution" and not (args.identity_reason or "").strip():
        parser.error("Embedding hypothesis requires --identity_reason")
    if args.operation == "reembed":
        if not args.provider or not args.model:
            parser.error("Re-embedding requires an explicit --provider and --model")
        spec = {"provider": args.provider, "model": args.model}
    else:
        if args.identity_status != "rebuilt_explicitly" or args.identity_reason:
            parser.error("Promotion preserves embedding identity; do not override it")
        if not args.candidate_batch or not args.approval_json:
            parser.error("Promotion requires --candidate_batch and --approval_json")
        if args.provider or args.model:
            parser.error("Promotion must use the base memory embedding model; use reembed to change it")
        spec = DiLuMemory.load(args.source_memory).embedding_spec
    env = load_private_env()
    client = None
    if spec["provider"] == "openai":
        from openai import OpenAI
        client = OpenAI(**compatible_api_settings(env, args.api_backend), timeout=30.0, max_retries=0)
    embedder = make_memory_embedder(spec, client=client, env=env)
    if args.max_embedding_input_tokens:
        if spec["provider"] != "openai" or spec["model"] != "text-embedding-ada-002":
            parser.error("The input-token budget is implemented for the pinned Ada002 tokenizer only")
        embedder.max_input_tokens = args.max_embedding_input_tokens
    if args.max_embedding_requests:
        embedder.max_requests = args.max_embedding_requests
    if args.operation == "reembed":
        result = reembed_memory(args.source_memory, args.output_json, embedder=embedder,
                                provider=spec["provider"], model=spec["model"],
                                identity_status=args.identity_status, identity_reason=args.identity_reason)
    else:
        result = promote_memory(args.source_memory, args.candidate_batch, args.approval_json,
                                args.output_json, embedder=embedder)
    print(f"Wrote {len(result['entries'])} entries to {args.output_json}")


if __name__ == "__main__":
    main()
