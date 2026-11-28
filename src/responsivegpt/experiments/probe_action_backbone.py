"""Two bounded public-fixture requests, never a driving benchmark or training run."""

import argparse
import hashlib
import json
from pathlib import Path
import time

from ..application.action_contract import attach_action_contract
from ..application.dilu_protocol import parse_action
from ..domain.logic import coerce_json
from ..infrastructure.account_config import load_private_env
from ..infrastructure.llm_jiekou import JiekouChatModel
from .backbone_profiles import load_backbone_profile
from .import_dilu_seed import write_artifact


MAX_REQUESTS = 2
MAX_BODY_BYTES = 4096
MAX_OUTPUT_TOKENS = 256
FIXTURES = [
    {"name": "full_json", "messages": [
        {"role": "system", "content": "This is a format-only protocol test, not a driving evaluation. Do not analyze or explain. Reply with exactly the JSON object {\"action_id\":4} and nothing else."},
        {"role": "user", "content": "Public synthetic highway scene: ego at x=0 m, speed 20 m/s; lead car at x=15 m, speed 10 m/s. Available actions: 1=IDLE, 3=FASTER, 4=SLOWER. No lane changes are available. For this format test copy exactly: {\"action_id\":4}"}]},
    {"name": "dilu_fewshot", "messages": [
        {"role": "system", "content": "This is a format-only protocol test, not a driving evaluation. Do not analyze or explain. Copy the requested short action string exactly."},
        {"role": "user", "content": "Public synthetic example: clear road, constant speed. Available actions: 1=IDLE, 3=FASTER, 4=SLOWER."},
        {"role": "assistant", "content": "Maintain speed. #### 1"},
        {"role": "user", "content": "Public synthetic current scene: ego speed 20 m/s; lead car 15 m ahead at 10 m/s. Available actions: 1=IDLE, 3=FASTER, 4=SLOWER. For this format test your entire reply must be exactly: #### 4"}]},
]


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def transport_sources():
    root = Path(__file__).resolve().parents[1]
    files = [root / "infrastructure" / name for name in ("anthropic_messages.py", "llm_jiekou.py")]
    files += [Path(__file__), root / "experiments" / "backbone_profiles.py"]
    return {str(p.relative_to(root)): _sha(p) for p in files}


def run_probe(profile_path, output_dir, *, allow_model_requests=False, model_factory=JiekouChatModel):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError("Use a new output directory; a prior probe must not be retried implicitly")
    profile = load_backbone_profile(profile_path)
    if profile["family"] != "claude":
        raise ValueError("This separately bounded probe is for the declared Claude supplementary backend")
    plan = {"schema_version": "action_backbone_probe_plan_v1", "backbone_profile": profile,
            "transport_sources": transport_sources(), "fixtures": FIXTURES,
            "max_requests": MAX_REQUESTS, "max_body_bytes_per_request": MAX_BODY_BYTES,
            "max_output_tokens_per_request": MAX_OUTPUT_TOKENS,
            "automatic_retries": 0, "fallback": False, "timeout_s_per_request": 60,
            "scope": "public_synthetic_protocol_compatibility_not_model_quality",
            "paid_execution_authorized": bool(allow_model_requests)}
    write_artifact(output / "plan.json", plan)
    if not allow_model_requests:
        return {"status": "offline_only", "model_requests": 0}
    env = load_private_env()
    if not env.get("JIEKOU_API_KEY"):
        raise ValueError("Missing project credential; no other provider may be substituted")
    llm = model_factory(api_key=env["JIEKOU_API_KEY"], base_url=profile["base_url"],
        primary_model=profile["model"], fallback_model=None, transport=profile["transport"],
        anthropic_base_url=profile["anthropic_base_url"], max_retries=0, timeout_s=60,
        max_completion_tokens=MAX_OUTPUT_TOKENS, cache_enabled=False)
    llm.configure_budget("protocol_probe", max_attempts=MAX_REQUESTS)
    wire_requests, checks = [], []

    def before_request(request):
        body = request.content
        payload = json.loads(body)
        if (len(wire_requests) >= MAX_REQUESTS or len(body) > MAX_BODY_BYTES
                or str(request.url) != profile["anthropic_base_url"].rstrip("/") + "/v1/messages"
                or payload.get("model") != profile["model"]
                or payload.get("max_tokens") != MAX_OUTPUT_TOKENS
                or payload.get("thinking") != {"type": "disabled"}
                or payload.get("stream") is not False or "seed" in payload):
            raise ValueError("Probe wire request exceeded its authorized content, route or budget")
        row = {"attempt": len(wire_requests) + 1, "body_bytes": len(body),
               "body_sha256": hashlib.sha256(body).hexdigest(), "public_payload": payload}
        # Persist before transport, including requests that later time out.
        write_artifact(output / f"request_{row['attempt']:02d}.json", row)
        wire_requests.append(row)

    llm.anthropic_client.client.event_hooks["request"].append(before_request)
    error = None
    started = time.monotonic()
    try:
        with llm.usage_context("protocol_probe"):
            for fixture in FIXTURES:
                text = llm.complete_messages(fixture["messages"], temperature=0.,
                                             max_completion_tokens=MAX_OUTPUT_TOKENS)
                write_artifact(output / (fixture["name"] + "_response.json"), {"text": text})
                if fixture["name"] == "full_json":
                    action = attach_action_contract(coerce_json(text), {
                        "frame_index": 0, "available_actions": [1, 3, 4], "scope": "public_synthetic_fixture"})["action_id"]
                else:
                    action = parse_action(text, [1, 3, 4])
                checks.append({"fixture": fixture["name"], "valid_action_id": action, "passed": True})
    except Exception as exc:
        error = {"type": type(exc).__name__, "http_status": getattr(exc, "status_code", None)}
    finally:
        result = {"schema_version": "action_backbone_probe_result_v1",
                  "status": "passed" if len(checks) == MAX_REQUESTS and error is None else "failed",
                  "plan_sha256": _sha(output / "plan.json"), "checks": checks, "error": error,
                  "wire_requests": len(wire_requests), "usage": llm.usage_summary(),
                  "elapsed_s": time.monotonic() - started, "automatic_retry": False,
                  "scope": plan["scope"], "formal_evaluation_completed": False}
        write_artifact(output / "result.json", result)
        llm.client.close()
        llm.anthropic_client.client.close()
    return result


def validate_probe(result_path, profile_path):
    result_path = Path(result_path)
    result = json.loads(result_path.read_bytes())
    plan_path = result_path.parent / "plan.json"
    plan = json.loads(plan_path.read_bytes())
    profile = load_backbone_profile(profile_path)
    usage = result.get("usage", {}).get("protocol_probe", {})
    if (result.get("schema_version") != "action_backbone_probe_result_v1"
            or result.get("status") != "passed" or result.get("wire_requests") != MAX_REQUESTS
            or result.get("plan_sha256") != _sha(plan_path)
            or plan.get("schema_version") != "action_backbone_probe_plan_v1"
            or plan.get("paid_execution_authorized") is not True
            or plan.get("backbone_profile") != profile
            or plan.get("transport_sources") != transport_sources()
            or plan.get("fixtures") != FIXTURES
            or [r.get("fixture") for r in result.get("checks", [])] != [f["name"] for f in FIXTURES]
            or any(r.get("passed") is not True or type(r.get("valid_action_id")) is not int
                   or r["valid_action_id"] not in [1, 3, 4] for r in result.get("checks", []))
            or usage.get("attempts") != MAX_REQUESTS or usage.get("failures") != 0
            or usage.get("protocol_failures") != 0
            or usage.get("reported_models") != {profile["model"]: MAX_REQUESTS}):
        raise ValueError("A successful, current-source live probe for the exact backbone profile is required")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backbone_profile", required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--allow_model_requests", action="store_true")
    args = parser.parse_args()
    result = run_probe(args.backbone_profile, args.output_dir, allow_model_requests=args.allow_model_requests)
    print(json.dumps({k: result[k] for k in ("status",) if k in result}))
    if result["status"] == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
