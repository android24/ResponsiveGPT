"""Run pinned original DiLu agents and Chroma in the isolated legacy environment."""

import argparse
from contextlib import redirect_stdout
from copy import deepcopy
import importlib
import importlib.metadata
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit

from ..application.dilu_closed_loop import run_episode, candidate_batch
from ..application.dilu_memory import DiLuMemory, _vector
from ..application.dilu_protocol import DiLuExperience, parse_action, UPSTREAM_COMMIT
from ..infrastructure.account_config import load_private_env, compatible_api_settings
from ..infrastructure.dilu_embedder import ADA002_PREPROCESSING
from ..infrastructure.dilu_embedder import make_memory_embedder
from .fetch_dilu_reference import verify_reference, REFERENCE_FILES
from .import_dilu_seed import write_artifact
from .verify_dilu_legacy import REQUIRED
from .verify_dilu_reference import _runner_reflection
from .run_dilu_closed_loop import official_environment_config


ORIGINAL_CHAT_MODEL = "gpt-4-1106-preview"


def load_model_substitution(path):
    content = Path(path).read_bytes()
    recipe = json.loads(content)
    if (recipe.get("schema_version") != "dilu_native_model_substitution_v1"
            or recipe.get("upstream_commit") != UPSTREAM_COMMIT
            or recipe.get("official_reproduction") is not False):
        raise ValueError("Expected an explicitly disclosed DiLu model-substitution recipe")
    for field in ("label", "reason", "driver_model", "reflection_model", "memory_path", "api_host"):
        if not isinstance(recipe.get(field), str) or not recipe[field].strip():
            raise ValueError(f"Missing substitution declaration: {field}")
    digest = recipe.get("memory_sha256")
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Substitution recipe requires a frozen memory hash")
    spec = recipe.get("embedding") or {}
    # This adaptation reuses the already rebuilt local seed, not a new remote embedding service.
    if (spec.get("provider") != "ollama" or spec.get("model") != "nomic-embed-text"
            or spec.get("dimension") != 768 or spec.get("metric") != "squared_l2"
            or spec.get("identity_status") != "rebuilt_explicitly"
            or not isinstance(spec.get("model_digest"), str) or not spec["model_digest"].strip()):
        raise ValueError("Substitution requires the frozen local Nomic embedding identity")
    return {**recipe, "recipe_sha256": hashlib.sha256(content).hexdigest()}


def make_substitution_embedder(recipe, env):
    if urlsplit(env.get("OLLAMA_BASE_URL", "http://localhost:11434")).hostname not in {
        "localhost", "127.0.0.1", "::1"
    }:
        raise ValueError("This substitution recipe permits local embeddings only")
    return make_memory_embedder(recipe["embedding"], client=None, env=env)


def bind_original_chat_models(driver, reflector, recipe=None):
    driver_model = recipe["driver_model"] if recipe else ORIGINAL_CHAT_MODEL
    reflection_model = recipe["reflection_model"] if recipe else ORIGINAL_CHAT_MODEL
    # Original ReflectionAgent hardcodes its model. Change only that backend field.
    driver.llm.model_name = driver_model
    if reflector is not None:
        reflector.llm.model_name = reflection_model


class LegacyCallBudget:
    """Cap LangChain invocations, including repair, before issuing requests."""
    def __init__(self, model, *, attempts, tokens):
        self.model, self.limit, self.token_limit = model, attempts, tokens
        self.attempts = self.successes = self.failures = self.reserved_tokens = 0
        self.last_response = None
        model.max_retries = 0

    def _reserve(self, messages):
        import tiktoken
        encoder = tiktoken.get_encoding("cl100k_base")
        reserve = sum(len(encoder.encode(m.content)) + 128 for m in messages) + self.model.max_tokens
        if self.attempts >= self.limit or self.reserved_tokens + reserve > self.token_limit:
            raise RuntimeError("Native DiLu request/token reservation budget exhausted")
        self.attempts += 1
        self.reserved_tokens += reserve

    def stream(self, messages):
        self._reserve(messages)
        try:
            yield from self.model.stream(messages)
            self.successes += 1
        except Exception:
            self.failures += 1
            raise

    def __call__(self, messages):
        self._reserve(messages)
        try:
            self.last_response = self.model(messages)
            self.successes += 1
            return self.last_response
        except Exception:
            self.failures += 1
            raise

    def usage(self):
        return {"invocations": self.attempts, "successes": self.successes, "failures": self.failures,
                "reserved_tokens": self.reserved_tokens, "provider_reported_tokens": None,
                "model": getattr(self.model, "model_name", None),
                "token_scope": "conservative_local_reservation_not_provider_billing"}


class _ScriptedModel:
    def __init__(self):
        self.available, self.index = [1], 0

    def stream(self, messages):
        from langchain.schema import AIMessage
        target = (0, 2, 3, 4, 1)[self.index % 5]
        self.index += 1
        yield AIMessage(content=f"Offline engineering control #### {target if target in self.available else 1}")


class NativeChromaMemory(DiLuMemory):
    def __init__(self, path, folder, embedder, *, max_queries, substitution=None):
        base = DiLuMemory.load(path)
        base.validate_embedding_identity()
        if type(max_queries) is not int or max_queries <= 0:
            raise ValueError("Native embedding query limit must be a positive integer")
        if substitution is not None:
            if (base.artifact_sha256 != substitution["memory_sha256"]
                    or base.embedding_spec != substitution["embedding"]):
                raise ValueError("Substitution memory hash or embedding identity differs from the frozen recipe")
        elif (base.embedding_spec.get("provider") != "openai"
                or base.embedding_spec.get("model") != "text-embedding-ada-002"
                or base.embedding_spec.get("dimension") != 1536
                or base.embedding_spec.get("preprocessing") != ADA002_PREPROCESSING):
            raise ValueError("Native reference memory requires the explicitly rebuilt Ada002 artifact")
        super().__init__(base.payload, artifact_sha256=base.artifact_sha256)
        from langchain.vectorstores import Chroma
        from chromadb.config import Settings
        self.embedder, self.max_queries, self.queries = embedder, max_queries, 0
        self.store = Chroma(persist_directory=folder, embedding_function=None,
                            client_settings=Settings(chroma_db_impl="duckdb+parquet", persist_directory=folder,
                                                     anonymized_telemetry=False))
        self.store._collection.add(ids=[e["id"] for e in self.entries],
                                   documents=[e["scenario_description"] for e in self.entries],
                                   metadatas=[{"memory_id": e["id"]} for e in self.entries],
                                   embeddings=[e["embedding"] for e in self.entries])

    def retrieve(self, description, top_k=3):
        if type(top_k) is not int or not 0 <= top_k <= len(self._entries):
            raise ValueError("Invalid native DiLu few-shot count")
        if top_k == 0:
            return []
        if self.queries >= self.max_queries:
            raise RuntimeError("Native DiLu embedding query budget exhausted")
        self.queries += 1
        query = self.embedder.embed_query if hasattr(self.embedder, "embed_query") else self.embedder.embed
        vector = _vector(query(description), self.embedding_spec["dimension"])
        result = self.store._collection.query(query_embeddings=[vector], n_results=top_k,
                                              include=["distances"])
        by_id = {e["id"]: e for e in self._entries}
        selected = []
        for key, score in zip(result["ids"][0], result["distances"][0]):
            entry = deepcopy(by_id[key])
            entry.pop("embedding")
            entry["distance"] = float(score)
            selected.append(entry)
        return selected


class NativeAgent:
    def __init__(self, driver, reflector, memory, *, root, few_shot_num=3):
        self.driver, self.reflector, self.memory, self.root = driver, reflector, memory, root
        self.few_shot_num = few_shot_num
        self.llm = driver.llm
        self.reflection_llm = reflector.llm if reflector else None

    def decide(self, description, actions):
        memories = self.memory.retrieve(description, self.few_shot_num) if self.few_shot_num else []
        if isinstance(self.driver.llm, _ScriptedModel):
            self.driver.llm.available = actions
        # Use the actual upstream scenario method's action text, not an adapted template.
        from .verify_dilu_reference import _available_description
        available = _available_description(self.root, actions)
        if isinstance(self.driver.llm, LegacyCallBudget):
            self.driver.llm.last_response = None
        with redirect_stdout(io.StringIO()):
            action, response, question, _ = self.driver.few_shot_decision(
                scenario_description=description, available_actions=available,
                driving_intensions="Drive safely and avoid collisons",
                fewshot_messages=[e["human_question"] for e in memories],
                fewshot_answers=[e["llm_response"] for e in memories])
        if type(action) is not int or action not in actions:
            raise ValueError("Original agent selected an unavailable action")
        repair = getattr(self.driver.llm, "last_response", None)
        return DiLuExperience(description, question, response, action, tuple(actions)), {
            "execution": "pinned_original_driver_method", "retrieved_memory_ids": [e["id"] for e in memories],
            "distances": [e["distance"] for e in memories],
            "action_repair_response": repair.content if repair is not None else None}

    def finish_episode(self, experiences, *, outcome, collision_index=None, **kwargs):
        if self.reflector is None:
            return {"status": "disabled", "candidates": [], "reflection_calls": 0}
        candidates = _runner_reflection(self.root, experiences,
                                       collision_index if outcome == "collision" else None, self.reflector)
        if outcome == "collision":
            indices = [i for i in range(collision_index, -1, -1) if experiences[i].action != 4][:1]
        else:
            indices = [i for i in range(len(experiences)) if i % 5 == 1]
        if len(indices) != len(candidates):
            raise ValueError("Original reflection output differs from its pinned selection contract")
        for index, candidate in zip(indices, candidates):
            candidate["decision_index"] = index
            if outcome == "collision":
                candidate["original_action"] = candidate["action"]
                candidate["corrected_action"] = parse_action(candidate["llm_response"], experiences[index].available_actions)
        return {"status": "pending_approval", "candidates": candidates,
                "reflection_calls": int(outcome == "collision" and bool(candidates))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream_root", required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--mode", choices=["smoke", "llm"], default="smoke")
    parser.add_argument("--seeds", type=int, nargs="+", default=[5838])
    parser.add_argument("--split", choices=["train", "evaluation"], default="evaluation")
    parser.add_argument("--memory_path")
    parser.add_argument("--model_substitution", help="Explicit frozen recipe; never an automatic fallback")
    parser.add_argument("--few_shot_num", type=int, default=3)
    parser.add_argument("--reflection", action="store_true")
    parser.add_argument("--allow_model_requests", action="store_true")
    parser.add_argument("--api_backend", choices=["project", "openai"], default="project")
    parser.add_argument("--max_driver_calls", type=int, default=40)
    parser.add_argument("--max_reflection_calls", type=int, default=3)
    parser.add_argument("--max_embedding_queries", type=int, default=40)
    parser.add_argument("--max_reserved_tokens", type=int, default=120000)
    args = parser.parse_args()
    if (not args.seeds or len(set(args.seeds)) != len(args.seeds) or any(seed < 0 for seed in args.seeds)
            or min(args.max_driver_calls, args.max_reflection_calls, args.max_embedding_queries,
                   args.max_reserved_tokens, args.few_shot_num) <= 0):
        parser.error("Use distinct nonnegative seeds and positive request/token/few-shot limits")
    if args.mode == "smoke" and (args.split != "evaluation" or args.reflection or args.allow_model_requests):
        parser.error("Native smoke cannot create training data or request models")
    if args.mode == "llm" and not args.allow_model_requests:
        parser.error("Native LLM execution requires --allow_model_requests")
    substitution = load_model_substitution(args.model_substitution) if args.model_substitution else None
    if substitution and not args.memory_path:
        args.memory_path = substitution["memory_path"]
    driver_model = substitution["driver_model"] if substitution else ORIGINAL_CHAT_MODEL
    reflection_model = substitution["reflection_model"] if substitution else ORIGINAL_CHAT_MODEL
    output = Path(args.output_dir)
    if output.exists():
        raise FileExistsError(output)
    root = verify_reference(args.upstream_root).resolve()
    versions = {name: importlib.metadata.version(name) for name in REQUIRED}
    if versions != REQUIRED:
        raise ValueError("Run this command in the pinned isolated DiLu dependency environment")
    sys.path.insert(0, str(root))
    from dilu.driver_agent.driverAgent import DriverAgent
    from dilu.driver_agent.reflectionAgent import ReflectionAgent
    from dilu.scenario.envScenario import EnvScenario
    import gymnasium as gym
    import highway_env  # noqa: F401
    memory, reflector = None, None
    with tempfile.TemporaryDirectory(prefix="dilu-native-memory-") as folder:
        if args.mode == "llm":
            private_env = load_private_env()
            settings = compatible_api_settings(private_env, args.api_backend)
            if substitution and urlsplit(settings["base_url"]).hostname != substitution["api_host"]:
                raise ValueError("Configured chat API host differs from the substitution recipe")
            os.environ.update(OPENAI_API_TYPE="openai", OPENAI_API_KEY=settings["api_key"],
                              OPENAI_API_BASE=settings["base_url"], OPENAI_CHAT_MODEL=driver_model)
            if substitution:
                embedder = make_substitution_embedder(substitution, private_env)
            else:
                from langchain.embeddings.openai import OpenAIEmbeddings
                embedder = OpenAIEmbeddings(model="text-embedding-ada-002", max_retries=0)
            memory = NativeChromaMemory(args.memory_path, folder, embedder,
                                        max_queries=args.max_embedding_queries, substitution=substitution)
            if args.few_shot_num > len(memory.entries):
                raise ValueError("Requested few-shot count exceeds frozen native memory")
            if args.split == "evaluation":
                memory.validate_evaluation_recordings([f"seed:{s}" for s in args.seeds], dataset="highway_env")
            driver = DriverAgent(None)
            if args.reflection:
                reflector = ReflectionAgent()
            bind_original_chat_models(driver, reflector, substitution)
            driver.llm = LegacyCallBudget(driver.llm, attempts=args.max_driver_calls, tokens=args.max_reserved_tokens)
            if reflector is not None:
                reflector.llm = LegacyCallBudget(reflector.llm, attempts=args.max_reflection_calls,
                                                 tokens=args.max_reserved_tokens)
        else:
            driver = DriverAgent.__new__(DriverAgent)
            driver.llm = _ScriptedModel()
        output.mkdir(parents=True)
        config = {"protocol": "dilu_native_model_substitution_v1" if substitution else "dilu_native_reference_v1",
                  "upstream_commit": UPSTREAM_COMMIT,
                  "source_blobs": REFERENCE_FILES, "dependencies": versions, "arguments": vars(args),
                  "native_reference_execution": True, "official_reproduction": False,
                  "wrapper_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  "memory_sha256": memory.artifact_sha256 if memory else None,
                  "embedding_identity": memory.embedding_spec if memory else None,
                  "chat_model": driver_model if args.mode == "llm" else None,
                  "reflection_model": reflection_model if reflector else None,
                  "model_substitution": substitution,
                  "original_chat_model": ORIGINAL_CHAT_MODEL,
                  "retrieval_backend": "chromadb_0.3.29" if memory else "disabled_smoke",
                  "scope": "native_source_integration_smoke" if args.mode == "smoke" else "native_source_controlled_run",
                  "deviations": ["explicit seeds and bounded request reservations", "verified vehicle outcomes",
                                 "video disabled", "pending candidates require external reviewed promotion",
                                 "original released embedding deployment remains unverified"]
                                + (["explicit driver/reflection/embedding model substitution"] if substitution else [])}
        write_artifact(output / "config.json", config)
        agent = NativeAgent(driver, reflector, memory, root=root, few_shot_num=args.few_shot_num if memory else 0)
        episodes = []
        for seed in args.seeds:
            if isinstance(driver.llm, _ScriptedModel):
                driver.llm.index = 0
            env = gym.make("highway-v0")
            try:
                env.unwrapped.configure(official_environment_config())
                env.reset(seed=seed)
                scenario = EnvScenario(env.unwrapped, "highway-v0", seed, str(output / f"seed_{seed}.db"))
                with (output / f"seed_{seed}.steps.jsonl").open("x", encoding="utf-8") as stream:
                    def record(item):
                        stream.write(json.dumps(item, allow_nan=False) + "\n")
                        stream.flush()
                    episode = run_episode(agent, env, scenario, seed=seed, reflection_enabled=args.reflection,
                                          split=args.split, controller=args.mode, on_step=record)
                episodes.append(episode)
                if episode["status"] != "completed":
                    break
            finally:
                env.close()
        summary = {"episodes": episodes, "completed": len(episodes) == len(args.seeds)
                   and all(e["status"] == "completed" for e in episodes),
                   "driver_usage": driver.llm.usage() if args.mode == "llm" else None,
                   "reflection_usage": reflector.llm.usage() if reflector else None,
                   "embedding_queries": memory.queries if memory else 0,
                   "embedding_usage": {"requests": getattr(memory.embedder, "requests", None),
                                       "total_tokens": getattr(memory.embedder, "total_tokens", None),
                                       "model_digest": getattr(memory.embedder, "model_digest", None)} if memory else None,
                   "chat_invocations": (driver.llm.attempts + (reflector.llm.attempts if reflector else 0)
                                        if args.mode == "llm" else 0),
                   "model_requests": 0 if args.mode == "smoke" else None}
        write_artifact(output / "summary.json", summary)
        write_artifact(output / "candidate_batch.json", candidate_batch(episodes,
                       memory_sha256=memory.artifact_sha256 if memory else None,
                       split=args.split, controller=args.mode, environment=config))
        print(json.dumps({"completed": summary["completed"], "episodes": len(episodes), "mode": args.mode}))
        if not summary["completed"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
