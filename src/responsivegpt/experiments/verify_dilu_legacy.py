"""Offline differential checks in the actual pinned DiLu dependency environment."""

import argparse
import ast
from copy import deepcopy
import hashlib
import importlib.metadata
import inspect
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from ..application.dilu_memory import DiLuMemory
from ..application.dilu_protocol import UPSTREAM_COMMIT
from ..infrastructure.dilu_embedder import Ada002MemoryEmbedder
from ..infrastructure.dilu_embedder import ADA002_PREPROCESSING
from .fetch_dilu_reference import verify_reference
from .import_dilu_seed import write_artifact, OFFICIAL_BLOBS, git_blob_sha
from .run_dilu_closed_loop import official_environment_config


REQUIRED = {"gymnasium": "0.28.1", "highway-env": "1.8.2", "langchain": "0.0.335",
            "chromadb": "0.3.29", "openai": "0.28.1", "numpy": "1.24.3"}


class _EmbeddingClient:
    def __init__(self, modern=False):
        self.modern = modern
        self.inputs = []

    def create(self, **kwargs):
        chunks = kwargs["input"]
        self.inputs.extend(deepcopy(chunks))
        data = [{"index": i, "embedding": [3. + (sum(c) % 13), 4. + len(c) % 7] + [0.] * 1534}
                for i, c in enumerate(chunks)]
        usage = {"total_tokens": sum(len(c) for c in chunks)}
        if self.modern:
            return SimpleNamespace(data=[SimpleNamespace(**d) for d in data], usage=SimpleNamespace(**usage))
        return {"data": data, "usage": usage}


def verify_legacy(upstream_root, official_memory, *, model_substitution=None):
    versions = {name: importlib.metadata.version(name) for name in REQUIRED}
    if versions != REQUIRED:
        raise ValueError(f"Use the pinned isolated DiLu environment: {versions}")
    root = verify_reference(upstream_root)
    from langchain.embeddings.openai import OpenAIEmbeddings
    from langchain.vectorstores import Chroma
    from chromadb.config import Settings
    import numpy as np
    import gymnasium as gym
    import highway_env  # noqa: F401 - register pinned environments
    import os

    checks = []
    for index, text in enumerate(("A vehicle ahead is slowing.\nMaintain a safe gap.", "safe road " * 9000)):
        original_client, modern_client = _EmbeddingClient(), _EmbeddingClient(modern=True)
        original = OpenAIEmbeddings(openai_api_key="offline-fixture-key", model="text-embedding-ada-002",
                                    max_retries=0)
        original.client = original_client
        port = Ada002MemoryEmbedder(SimpleNamespace(embeddings=modern_client), "text-embedding-ada-002")
        expected, actual = original.embed_query(text), port.embed(text)
        error = max(abs(a - b) for a, b in zip(expected, actual))
        checks.append({"name": f"ada_preprocessing_{index}", "passed": original_client.inputs == modern_client.inputs
                       and error < 1e-12, "chunks": len(original_client.inputs), "max_vector_error": error})

    source = DiLuMemory.load(official_memory)
    for name, digest in OFFICIAL_BLOBS.items():
        stored = source.payload.get("source", {}).get("files", {}).get(name, {})
        if stored.get("git_blob_sha") != digest:
            raise ValueError("Use the verified official vector import for controlled backend probes")
    entries = source.entries
    queries = {f"stored_vector_{i}": e["embedding"] for i, e in enumerate(entries)}
    queries.update({f"midpoint_{i}": [(a + b) / 2 for a, b in zip(entries[i]["embedding"], entries[i + 1]["embedding"])]
                    for i in range(min(5, len(entries) - 1))})
    embedder = SimpleNamespace(embed_query=lambda text: queries[text])
    backend_results = {}
    exact_checks = []
    with tempfile.TemporaryDirectory(prefix="dilu-chroma-probe-") as folder:
        store = Chroma(embedding_function=embedder, persist_directory=folder,
                       client_settings=Settings(chroma_db_impl="duckdb+parquet", persist_directory=folder,
                                                anonymized_telemetry=False))
        store._collection.add(ids=[e["id"] for e in entries], documents=[e["scenario_description"] for e in entries],
                              metadatas=[{"reference_id": e["id"]} for e in entries],
                              embeddings=[e["embedding"] for e in entries])
        # Query vectors are controlled existing vectors/midpoints, not newly identified model embeddings.
        payload = source.payload
        payload["embedding"]["identity_status"] = "controlled_vector_probe_only"
        exact = DiLuMemory(payload, SimpleNamespace(embed=lambda text: queries[text]))
        for name in queries:
            expected = [doc.metadata["reference_id"] for doc, score in store.similarity_search_with_score(name, k=3)]
            actual = [e["id"] for e in exact.retrieve(name, 3)]
            backend_results[name] = expected
            exact_checks.append({"name": "chroma_top3_" + name, "passed": expected == actual,
                                 "chroma_ids": expected, "exact_l2_ids": actual})
        store._client.reset()

    from .run_dilu_native import NativeChromaMemory
    with tempfile.TemporaryDirectory(prefix="dilu-native-probe-") as folder:
        controlled = source.payload
        controlled["embedding"].update(model="text-embedding-ada-002", preprocessing=ADA002_PREPROCESSING,
                                        identity_status="controlled_stored_vector_probe_only")
        artifact = Path(folder) / "controlled.json"
        write_artifact(artifact, controlled)
        native = NativeChromaMemory(artifact, str(Path(folder) / "index"), embedder, max_queries=len(queries))
        for name, expected in backend_results.items():
            actual = [e["id"] for e in native.retrieve(name, 3)]
            checks.append({"name": "native_chroma_" + name, "passed": expected == actual,
                           "reference_ids": expected, "native_ids": actual})
        native.store._client.reset()

    path = root / "run_dilu.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    setup = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "setup_env")
    namespace = {"np": np, "os": os}
    exec(compile(ast.Module(body=[setup], type_ignores=[]), str(path), "exec"), namespace)
    config = {"OPENAI_API_TYPE": "openai", "OPENAI_KEY": "offline-fixture-key", "OPENAI_CHAT_MODEL": "fixture",
              "vehicle_count": 15, "other_vehicle_type": "highway_env.vehicle.behavior.IDMVehicle",
              "simulation_duration": 20, "vehicles_density": 2.0}
    with patch.dict(os.environ):
        expected_config = namespace["setup_env"](config)["highway-v0"]
    actual_config = official_environment_config()
    plain_expected = json.loads(json.dumps(expected_config, default=lambda value: value.tolist()))
    checks.append({"name": "environment_config", "passed": plain_expected == actual_config})
    for seed in (5838, 2421, 7294):
        left = right = None
        matched, steps, exercised = True, 0, set()
        try:
            left, right = gym.make("highway-v0"), gym.make("highway-v0")
            left.unwrapped.configure(expected_config)
            right.unwrapped.configure(actual_config)
            a, _ = left.reset(seed=seed)
            b, _ = right.reset(seed=seed)
            matched = bool(np.array_equal(a, b))
            for index in range(20):
                actions = left.unwrapped.get_available_actions()
                matched = matched and actions == right.unwrapped.get_available_actions()
                target = (0, 2, 3, 4, 1)[index % 5]
                action = target if target in actions else 1
                exercised.add(action)
                a = left.step(action)
                b = right.step(action)
                steps += 1
                matched = matched and bool(np.array_equal(a[0], b[0])) and a[1:4] == b[1:4]
                if a[2] or a[3] or b[2] or b[3]:
                    break
            checks.append({"name": f"simulator_trajectory_{seed}", "passed": bool(matched),
                           "steps": steps, "exercised_actions": sorted(exercised)})
        finally:
            if left is not None:
                left.close()
            if right is not None:
                right.close()
    recipe = None
    if model_substitution:
        from contextlib import redirect_stdout
        import io
        import sys
        from .run_dilu_native import load_model_substitution, bind_original_chat_models
        recipe = load_model_substitution(model_substitution)
        substituted = DiLuMemory.load(recipe["memory_path"])
        entries = substituted.entries
        probes = {f"stored_vector_{i}": e["embedding"] for i, e in enumerate(entries)}
        probes.update({f"midpoint_{i}": [(a + b) / 2 for a, b in zip(entries[i]["embedding"], entries[i + 1]["embedding"])]
                       for i in range(min(5, len(entries) - 1))})
        with tempfile.TemporaryDirectory(prefix="dilu-nomic-reference-") as folder:
            store = Chroma(embedding_function=None, persist_directory=folder,
                           client_settings=Settings(chroma_db_impl="duckdb+parquet", persist_directory=folder,
                                                    anonymized_telemetry=False))
            store._collection.add(ids=[e["id"] for e in entries], documents=[e["scenario_description"] for e in entries],
                                  metadatas=[{"reference_id": e["id"]} for e in entries],
                                  embeddings=[e["embedding"] for e in entries])
            expected = {name: store._collection.query(query_embeddings=[vector], n_results=3)["ids"][0]
                        for name, vector in probes.items()}
            store._client.reset()
        with tempfile.TemporaryDirectory(prefix="dilu-nomic-native-") as folder:
            # Controlled vectors test backend routing; no Ollama or remote model is contacted.
            native = NativeChromaMemory(recipe["memory_path"], folder,
                                        SimpleNamespace(embed=lambda name: probes[name]),
                                        max_queries=len(probes), substitution=recipe)
            for name, ids in expected.items():
                actual = [e["id"] for e in native.retrieve(name, 3)]
                checks.append({"name": "substituted_native_chroma_" + name, "passed": ids == actual,
                               "reference_ids": ids, "native_ids": actual})
            native.store._client.reset()
        sys.path.insert(0, str(root.resolve()))
        try:
            from dilu.driver_agent.driverAgent import DriverAgent
            from dilu.driver_agent.reflectionAgent import ReflectionAgent
            with patch.dict(os.environ, OPENAI_API_TYPE="openai", OPENAI_API_KEY="offline-fixture-key",
                            OPENAI_API_BASE="https://api.jiekou.ai/openai", OPENAI_CHAT_MODEL="gpt-4-1106-preview"):
                with redirect_stdout(io.StringIO()):
                    driver, reflector = DriverAgent(None), ReflectionAgent()
                before = [{key: getattr(a.llm, key) for key in ("temperature", "max_tokens", "request_timeout", "streaming")}
                          for a in (driver, reflector)]
                bind_original_chat_models(driver, reflector, recipe)
                for name, agent, original in zip(("driver", "reflection"), (driver, reflector), before):
                    actual = {key: getattr(agent.llm, key) for key in original}
                    checks.append({"name": "substituted_original_" + name,
                                   "passed": agent.llm.model_name == recipe[name + "_model"] and actual == original,
                                   "model": agent.llm.model_name, "original_parameters_preserved": actual == original})
        finally:
            sys.path.remove(str(root.resolve()))
    return {"schema_version": "dilu_legacy_differential_v1", "upstream_commit": UPSTREAM_COMMIT,
            "dependencies": versions, "checks": checks, "passed": all(c["passed"] for c in checks),
            "check_count": len(checks), "model_requests": 0,
            "exact_l2_diagnostics": exact_checks,
            "exact_l2_all_probes_match": all(c["passed"] for c in exact_checks),
            "model_substitution": recipe,
            "source_file_hashes": {str(path): hashlib.sha256(Path(path).read_bytes()).hexdigest()
                                   for path in (inspect.getfile(OpenAIEmbeddings), inspect.getfile(Chroma))},
            "scope": "real_pinned_dependencies_with_controlled_embeddings_and_scripted_actions",
            "limitations": ["No provider embedding identity or real-query relevance verified",
                            "Finite stored-vector/midpoint probes do not prove universal HNSW equivalence",
                            "Trajectories use identical scripted controls, not LLM policy performance",
                            "No human-reviewed reflection training or held-out learning evaluation"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream_root", required=True)
    parser.add_argument("--official_memory", required=True)
    parser.add_argument("--output_json", required=True)
    parser.add_argument("--model_substitution")
    args = parser.parse_args()
    # Embedding transport is in-process; disable all outbound socket connections.
    with patch("socket.socket.connect", side_effect=AssertionError("Offline reference checks forbid network requests")):
        result = verify_legacy(args.upstream_root, args.official_memory, model_substitution=args.model_substitution)
    write_artifact(args.output_json, result)
    print(json.dumps({k: result[k] for k in ("passed", "check_count", "model_requests", "scope")}))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
