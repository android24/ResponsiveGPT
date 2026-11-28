"""Import the pinned official Parquet memory without Chroma, pickle or API calls."""

import argparse
import hashlib
import json
from pathlib import Path

from ..application.dilu_memory import DiLuMemory
from ..application.dilu_protocol import UPSTREAM_COMMIT


OFFICIAL_BLOBS = {
    "chroma-collections.parquet": "966c98f30e30475e836d5ac8e4d36c49a42c63c4",
    "chroma-embeddings.parquet": "54e3676be05bc41f69077fd0d607521dcea65332",
}


def git_blob_sha(content):
    return hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()


def write_artifact(path, payload):
    # Serialize/validate before creating the destination; never replace a frozen artifact.
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)


def import_official_memory(source_dir, output_json):
    import pyarrow.parquet as pq

    root = Path(source_dir)
    hashes = {}
    for name, expected in OFFICIAL_BLOBS.items():
        content = (root / name).read_bytes()
        if git_blob_sha(content) != expected:
            raise ValueError(f"Not the pinned official memory file: {name}")
        hashes[name] = {"git_blob_sha": expected, "sha256": hashlib.sha256(content).hexdigest()}
    collections = pq.read_table(root / "chroma-collections.parquet").to_pylist()
    rows = pq.read_table(root / "chroma-embeddings.parquet").to_pylist()
    if len(collections) != 1 or collections[0]["name"] != "langchain" or not rows:
        raise ValueError("Unexpected official Chroma collection")
    entries = []
    for row in rows:
        if row["collection_uuid"] != collections[0]["uuid"]:
            raise ValueError("Memory belongs to another collection")
        metadata = json.loads(row["metadata"])
        entries.append({
            "id": row["id"], "scenario_description": row["document"],
            "human_question": metadata["human_question"], "llm_response": metadata["LLM_response"],
            "action": metadata["action"], "comments": metadata.get("comments", ""),
            "embedding": row["embedding"], "original_metadata": metadata,
            "provenance": {
                "dataset": "dilu_official_simulator_memory", "split": "memory",
                "recording_id": f"official_bundle:{UPSTREAM_COMMIT}:20_mem",
                "granularity": "bundle", "simulation_seed": None,
                "source_memory_id": row["id"], "upstream_commit": UPSTREAM_COMMIT,
            },
        })
    payload = {
        "schema_version": "dilu_memory_v1", "upstream_commit": UPSTREAM_COMMIT,
        "source": {"repository": "PJLab-ADG/DiLu", "path": "memories/20_mem",
                   "files": hashes, "license": "Apache-2.0",
                   "simulation_seed_disjointness": "unverified_original_seeds_not_released"},
        "embedding": {
            "provider": "openai", "model": "unverified-original-model",
            "dimension": len(entries[0]["embedding"]), "metric": "squared_l2",
            "identity_status": "unverified_legacy",
            "reason": "Original Parquet files do not identify the embedding model or deployment",
        },
        "entries": entries,
    }
    DiLuMemory(payload)
    write_artifact(output_json, payload)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source_dir", required=True)
    parser.add_argument("--output_json", required=True)
    args = parser.parse_args()
    result = import_official_memory(args.source_dir, args.output_json)
    print(json.dumps({"entries": len(result["entries"]), "embedding": result["embedding"]}, indent=2))


if __name__ == "__main__":
    main()
