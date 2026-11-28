"""Validate/export an upstream Chroma collection dump without calling any model."""

import argparse
import hashlib
import json
from pathlib import Path

from ..application.dilu_memory import DiLuMemory
from ..application.dilu_protocol import UPSTREAM_COMMIT


def export_memory(collection_path, provenance_path, output_path, *, provider, model):
    collection_bytes = Path(collection_path).read_bytes()
    provenance_bytes = Path(provenance_path).read_bytes()
    source = json.loads(collection_bytes)
    provenance = json.loads(provenance_bytes)
    ids = source["ids"]
    if not ids or any(len(source[key]) != len(ids) for key in ("documents", "metadatas", "embeddings")):
        raise ValueError("Incomplete Chroma collection export")
    entries = []
    for index, memory_id in enumerate(ids):
        metadata = source["metadatas"][index]
        entries.append({
            "id": str(memory_id), "scenario_description": source["documents"][index],
            "human_question": metadata["human_question"], "llm_response": metadata["LLM_response"],
            "action": int(metadata["action"]), "comments": metadata.get("comments", ""),
            "embedding": source["embeddings"][index], "provenance": provenance[str(memory_id)],
        })
    payload = {
        "schema_version": "dilu_memory_v1", "upstream_commit": UPSTREAM_COMMIT,
        "source_collection_sha256": hashlib.sha256(collection_bytes).hexdigest(),
        "source_provenance_sha256": hashlib.sha256(provenance_bytes).hexdigest(),
        "embedding": {"provider": provider, "model": model, "metric": "squared_l2",
                      "dimension": len(entries[0]["embedding"])},
        "entries": entries,
    }
    DiLuMemory(payload)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection_json", required=True)
    parser.add_argument("--provenance_json", required=True)
    parser.add_argument("--output_json", required=True)
    parser.add_argument("--embedding_provider", choices=["openai", "ollama"], required=True)
    parser.add_argument("--embedding_model", required=True)
    args = parser.parse_args()
    payload = export_memory(args.collection_json, args.provenance_json, args.output_json,
                            provider=args.embedding_provider, model=args.embedding_model)
    print(f"Exported {len(payload['entries'])} validated decision-level memories")


if __name__ == "__main__":
    main()
