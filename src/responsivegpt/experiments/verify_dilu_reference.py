"""Compare the port with executed, hash-pinned upstream functions without APIs."""

import argparse
import ast
from contextlib import nullcontext
from copy import deepcopy
import json
import hashlib
from pathlib import Path
import textwrap
import time
from types import SimpleNamespace

from ..application.dilu_memory import DiLuMemory
from ..application.dilu_protocol import DiLuAgent, DiLuExperience, UPSTREAM_COMMIT
from .fetch_dilu_reference import verify_reference, REFERENCE_FILES
from .import_dilu_seed import write_artifact


class RecordedModel:
    def __init__(self, answers):
        self.answers = iter(answers)
        self.messages = []

    def complete_messages(self, messages, **kwargs):
        self.messages.append(deepcopy(messages))
        return next(self.answers)

    def stream(self, messages):
        yield self(messages)

    def __call__(self, messages):
        self.messages.append([{"role": m.role, "content": m.content} for m in messages])
        return SimpleNamespace(content=next(self.answers))


def _message(role):
    return lambda *, content: SimpleNamespace(role=role, content=content)


def _namespace():
    return {"textwrap": textwrap, "time": time, "print": lambda *a, **k: None,
            "EnvScenario": object, "List": list, "delimiter": "####",
            "SystemMessage": _message("system"), "HumanMessage": _message("user"),
            "AIMessage": _message("assistant"), "get_openai_callback": nullcontext,
            "Document": lambda **k: SimpleNamespace(**k)}


def _load_class(path, name):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
    namespace = _namespace()
    # Execute the verified class unchanged, bypassing only its network constructor.
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


def _available_description(root, actions):
    path = root / "dilu/scenario/envScenario.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    values = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == "ACTIONS_DESCRIPTION" for t in n.targets))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "EnvScenario")
    function = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "availableActionsDescription")
    namespace = {"ACTIONS_DESCRIPTION": values}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"), namespace)
    return namespace["availableActionsDescription"](SimpleNamespace(
        env=SimpleNamespace(get_available_actions=lambda: list(actions))))


def _runner_reflection(root, experiences, collision_index, reflector):
    path = root / "run_dilu.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    main = next(n for n in tree.body if isinstance(n, ast.If) and isinstance(n.test, ast.Compare))
    tries = [n for n in ast.walk(main) if isinstance(n, ast.Try) and n.finalbody]
    branches = [n for block in tries for n in block.finalbody if isinstance(n, ast.If)
                and isinstance(n.test, ast.Name) and n.test.id == "REFLECTION"]
    if len(branches) != 1:
        raise ValueError("Pinned upstream reflection control block not found uniquely")
    calls = []
    memory = SimpleNamespace(addMemory=lambda *a, **k: calls.append({
        "scenario_description": a[0], "human_question": a[1], "llm_response": a[2],
        "action": a[3], "comments": k["comments"]}),
        scenario_memory=SimpleNamespace(_collection=SimpleNamespace(get=lambda **k: {"embeddings": []})))
    namespace = _namespace()
    namespace.update(REFLECTION=True, collision_frame=-1 if collision_index is None else collision_index,
                     docs=[{"sce_descrip": e.scenario_description, "human_question": e.human_question,
                            "response": e.llm_response, "action": e.action, "sce": None} for e in experiences],
                     RA=reflector, updated_memory=memory, input=lambda *a: "Y")
    exec(compile(ast.Module(body=branches, type_ignores=[]), str(path), "exec"), namespace)
    return calls


class _Collection:
    def __init__(self, entries):
        self.entries = deepcopy(entries)

    def get(self, *, where_document=None, **kwargs):
        entries = self.entries if where_document is None else [
            e for e in self.entries if where_document["$contains"] in e["scenario_description"]]
        return {"ids": [e["id"] for e in entries], "embeddings": [e["embedding"] for e in entries]}

    def update(self, *, ids, metadatas):
        entry = next(e for e in self.entries if e["id"] == ids)
        entry.update(human_question=metadatas["human_question"], llm_response=metadatas["LLM_response"],
                     action=metadatas["action"], comments=metadatas["comments"])

    def add_documents(self, documents):
        for doc in documents:
            self.entries.append({"id": str(len(self.entries)), "scenario_description": doc.page_content,
                                 "human_question": doc.metadata["human_question"],
                                 "llm_response": doc.metadata["LLM_response"], "action": doc.metadata["action"],
                                 "comments": doc.metadata["comments"], "embedding": [1., 0.]})


def _projection(entries):
    fields = ("scenario_description", "human_question", "llm_response", "action", "comments")
    return [{k: e.get(k, "") for k in fields} for e in entries]


def verify_contracts(upstream_root):
    root = verify_reference(upstream_root)
    driver_type = _load_class(root / "dilu/driver_agent/driverAgent.py", "DriverAgent")
    reflection_type = _load_class(root / "dilu/driver_agent/reflectionAgent.py", "ReflectionAgent")
    memory_type = _load_class(root / "dilu/driver_agent/vectorStore.py", "DrivingMemory")
    checks = []

    def compare(name, expected, actual):
        item = {"name": name, "passed": expected == actual}
        if not item["passed"]:
            item.update(expected=expected, actual=actual)
        checks.append(item)

    descriptions = ["Ego speed 20 m/s. Nearby vehicle ahead.", "A driver's lane has <literal> markers.\nNext line."]
    for index, (actions, action, shots, answers) in enumerate([
            *[(tuple(range(5)), a, 3, [f"Decision #### {a}"]) for a in range(5)],
            ((1, 3, 4), 4, 0, ["Decision #### 4"]),
            ((1, 4), 1, 3, ["Decision #### 1"]),
            ((1, 3, 4), 4, 3, ["invalid", "#### 4"])]):
        description = descriptions[index % 2]
        memories = [{"id": str(i), "distance": float(i), "human_question": f"Historical question {i}",
                     "llm_response": f"Historical answer {i} #### 1"}
                    for i in range(shots)]
        original_model, port_model = RecordedModel(answers), RecordedModel(answers)
        original = driver_type.__new__(driver_type)
        original.llm = original_model
        expected = original.few_shot_decision(
            scenario_description=description, available_actions=_available_description(root, actions),
            driving_intensions="Drive safely and avoid collisons",
            fewshot_messages=[e["human_question"] for e in memories],
            fewshot_answers=[e["llm_response"] for e in memories])
        memory = SimpleNamespace(entries=memories, retrieve=lambda *a: memories) if shots else None
        experience, _ = DiLuAgent(port_model, memory, few_shot_num=shots).decide(description, actions)
        compare(f"driver_{index}_action_response_question", list(expected[:3]),
                [experience.action, experience.llm_response, experience.human_question])
        compare(f"driver_{index}_messages", original_model.messages, port_model.messages)

    reflection_answer = (
        "#### Analysis of the mistake:\nGap was insufficient.\n"
        "#### What should ChatGPT do to avoid such errors in the future:\nBrake earlier.\n"
        "#### Corrected version of ChatGPT response:\nResponse to user:#### 4")
    for name, actions, collision in (("collision_backtrack", [1, 3, 4], 2),
                                     ("collision_first", [0], 0),
                                     ("all_braking", [4, 4], 1),
                                     ("success", [1] * 12, None)):
        experiences = [DiLuExperience(f"scene {i}", f"question {i}\nsecond line", f"answer {i} #### {a}",
                                     a, tuple(range(5))) for i, a in enumerate(actions)]
        original_model, port_model = RecordedModel([reflection_answer]), RecordedModel([reflection_answer])
        original = reflection_type.__new__(reflection_type)
        original.llm = original_model
        expected = _runner_reflection(root, experiences, collision, original)
        actual = DiLuAgent(port_model, None, few_shot_num=0).finish_episode(
            experiences, outcome="success" if collision is None else "collision",
            collision_index=collision, closed_loop=True, approved=True)
        compare(name + "_stored_metadata", _projection(expected), _projection(actual["candidates"]))
        compare(name + "_reflection_messages", original_model.messages, port_model.messages)

    entries = [{"id": "0", "scenario_description": "The lane has a nearby car.", "human_question": "old",
                "llm_response": "#### 1", "action": 1, "comments": "", "embedding": [1., 0.],
                "provenance": {"dataset": "highway_env", "recording_id": "seed:1", "split": "train"}}]
    payload = {"schema_version": "dilu_memory_v1", "upstream_commit": UPSTREAM_COMMIT,
               "embedding": {"provider": "openai", "model": "fixture", "dimension": 2, "metric": "squared_l2"},
               "entries": entries}
    port = DiLuAgent(RecordedModel([]), DiLuMemory(payload), few_shot_num=0)
    collection = _Collection(entries)
    original = memory_type.__new__(memory_type)
    original.encode_type = "sce_language"
    original.scenario_memory = SimpleNamespace(_collection=collection, add_documents=collection.add_documents)
    for index, description in enumerate(("lane", "ego's scene", "egos scene", "unique new scene")):
        original.addMemory(description, f"question {index}", "#### 1", 1, comments="no-mistake-direct")
        exp = DiLuExperience(description, f"question {index}", "#### 1", 1, tuple(range(5)))
        port.finish_episode([exp, exp], outcome="success", closed_loop=True, approved=True)
        compare(f"memory_upsert_{index}", _projection(collection.entries), _projection(port.updated_experiences))

    return {"schema_version": "dilu_reference_differential_v1", "upstream_commit": UPSTREAM_COMMIT,
            "source_blobs": REFERENCE_FILES, "checks": checks,
            "passed": all(c["passed"] for c in checks), "check_count": len(checks),
            "model_requests": 0, "scope": "pinned_function_execution_with_recorded_transport_and_storage",
            "port_source_sha256": {
                str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in
                (Path(__file__).parents[1] / "application/dilu_protocol.py",
                 Path(__file__).parents[1] / "application/dilu_memory.py",
                 Path(__file__).with_name("build_dilu_memory.py"))},
            "not_verified": ["provider embeddings", "Chroma/HNSW ranking", "legacy dependency runtime",
                             "simulator trajectory equivalence", "LLM performance or reflection benefit"],
            "intentional_guards": ["reject unavailable actions and unrepaired invalid outputs",
                                   "reject malformed reflection sections", "require verified completed outcomes",
                                   "require train provenance and explicit reviewed memory promotion"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream_root", required=True)
    parser.add_argument("--output_json", required=True)
    args = parser.parse_args()
    result = verify_contracts(args.upstream_root)
    write_artifact(args.output_json, result)
    print(json.dumps({k: result[k] for k in ("passed", "check_count", "model_requests", "scope")}))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
