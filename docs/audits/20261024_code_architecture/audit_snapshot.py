"""Generate a read-only source inventory and network-blocked audit probes.

Only this audit directory and temporary synthetic fixtures are written.
Observed defects are recorded, not treated as scientific experiment results.
"""

import ast
from collections import Counter, defaultdict
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import csv
import hashlib
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]


def write_json(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def inventory():
    source_root = ROOT / "src"
    modules, trees = {}, {}
    for path in sorted((source_root / "responsivegpt").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
        name = ".".join(path.relative_to(source_root).with_suffix("").parts)
        if name.endswith(".__init__"):
            name = name[:-9]
        modules[name] = {
            "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "lines": len(text.splitlines()),
            "classes": [{"name": n.name, "line": n.lineno} for n in ast.walk(tree) if isinstance(n, ast.ClassDef)],
            "top_level_functions": [{"name": n.name, "line": n.lineno} for n in tree.body
                                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))],
            "function_method_count": sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(tree)),
            "main_guard": any(isinstance(n, ast.If) and "__name__" in ast.unparse(n.test)
                              and "__main__" in ast.unparse(n.test) for n in tree.body),
        }
        trees[name] = tree
    references = Counter()
    for name, tree in trees.items():
        item = modules[name]
        package = name if item["path"].endswith("__init__.py") else name.rsplit(".", 1)[0]
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                references[node.id] += 1
            elif isinstance(node, ast.Attribute):
                references[node.attr] += 1
            if isinstance(node, ast.Import):
                imports.update(n.name for n in node.names if n.name in modules)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    prefix = package.split(".")[:len(package.split(".")) - node.level + 1]
                    base = ".".join(prefix + ([base] if base else []))
                if base in modules:
                    imports.add(base)
                imports.update(base + "." + alias.name for alias in node.names
                               if base + "." + alias.name in modules)
        item["internal_imports"] = sorted(imports)
    inbound = defaultdict(list)
    for name, item in modules.items():
        for dependency in item["internal_imports"]:
            inbound[dependency].append(name)
    layers = defaultdict(lambda: {"files": 0, "lines": 0, "classes": 0, "functions_methods": 0})
    no_class_load = []
    for name, item in modules.items():
        item["imported_by"] = sorted(inbound[name])
        parts = name.split(".")
        group = parts[1] if len(parts) > 1 else "root"
        row = layers[group]
        row["files"] += 1
        row["lines"] += item["lines"]
        row["classes"] += len(item["classes"])
        row["functions_methods"] += item["function_method_count"]
        no_class_load.extend({"module": name, **symbol} for symbol in item["classes"]
                             if references[symbol["name"]] == 0)
    kb = {}
    for path in sorted((ROOT / "src/responsivegpt/data/kb").glob("*.json")):
        docs = json.loads(path.read_text(encoding="utf-8"))
        kb[path.name] = {"count": len(docs), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                         "jurisdictions": dict(Counter(d.get("jurisdiction", "") for d in docs)),
                         "sources": dict(Counter(d.get("source", "") for d in docs))}
    result = {"scope": "All src Python modules, including nested imports; not runtime coverage or dead-code proof",
              "layers": dict(layers), "module_count": len(modules),
              "no_class_load_in_src_candidates": no_class_load, "kb_files": kb, "modules": modules}
    write_json("module_inventory.json", result)
    lines = ["# Python Module Inventory", "", "Generated from the current working tree. Imports include function-local imports; presence is not execution proof.",
             "", "| Module | Lines | Classes | Top-Level Functions | Internal Importers | CLI |", "|---|---:|---|---|---:|---|"]
    for name, item in modules.items():
        label = name.removeprefix("responsivegpt.")
        classes = ", ".join(x["name"] for x in item["classes"]) or "-"
        functions = ", ".join(x["name"] for x in item["top_level_functions"]) or "-"
        lines.append(f"| [{label}](<{item['path']}>) | {item['lines']} | {classes} | {functions} | {len(item['imported_by'])} | {'yes' if item['main_guard'] else '-'} |")
    (OUT / "MODULES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"module_count": len(modules), "layers": dict(layers), "no_class_load_candidates": no_class_load}


def probes():
    from responsivegpt.application.planning_service import PlanningService
    from responsivegpt.application.layered_profile_learner import LayeredProfileLearner
    from responsivegpt.application.service import ResponsiveGPTService
    from responsivegpt.domain.triggers import TriggerEvent
    from responsivegpt.infrastructure.profile_loader import materialize_profile_for_scene
    from responsivegpt.infrastructure.profile_repo import JsonProfileRepository
    from responsivegpt.evaluation.planning_quality import compute_planning_quality
    from responsivegpt.interface.adapters.ind_scene_sequence_adapter import InDSceneSequenceAdapter
    from responsivegpt.evaluation.safety_metrics import compute_frame_safety_metrics, thresholds_for_dataset
    import test_action_workflow as workflow

    results = {}
    class Model:
        def __init__(self, name, seed):
            self.primary_model, self.seed, self.calls = name, seed, 0

        def complete_json(self, *args):
            self.calls += 1
            return {"risk_forecast": {"risk_level": "high"},
                    "staleness_control": {"valid_for_frames": 10},
                    "reactive_guidance": {"fast_rule_hint": self.primary_model},
                    "diagnostics": {"fallback": False}}

    with tempfile.TemporaryDirectory() as temp:
        first, second = Model("synthetic-model-A", 0), Model("synthetic-model-B", 1)
        args = dict(dataset="ind", driver_type="balanced", feedback="", planning_interval=20,
                    current_frame=0, time_horizon_s=3., recent_scene_summaries="[]",
                    recent_safety_summaries="[]", recent_decision_summaries="[]", current_safety_snapshot="{}")
        PlanningService(first, cache_dir=temp).plan(**args)
        planner = PlanningService(second, cache_dir=temp)
        output = planner.plan(**args)
        results["planning_cache_cross_model_seed"] = {
            "model_A_calls": first.calls, "model_B_calls": second.calls,
            "second_cache_hit": planner.last_cache_hit,
            "second_hint": output["reactive_guidance"]["fast_rule_hint"],
            "observed_defect": second.calls == 0 and planner.last_cache_hit,
        }

    def metric(risky):
        return SimpleNamespace(unsafe_ttc=risky, unsafe_drac=False, unsafe_dcpa=False,
                               unsafe_future_distance=False, physical_risk_index=0.)
    forecast = {"risk_forecast": {"risk_level": "high", "time_horizon_s": 3.0}}
    scenes = [metric(False) for _ in range(100)]
    scenes[50] = metric(True)
    report = compute_planning_quality([{"frame_pos": 0, "planning": forecast}], scenes, [{}] * 100)
    sparse = compute_planning_quality([{"frame_pos": 50, "planning": forecast}], [metric(True)] * 3, [{}] * 3)
    censored = compute_planning_quality([{"frame_pos": 0, "planning": forecast}], [metric(False)], [{}])
    results["planning_evaluation_window"] = {
        "assumed_source_fps_for_fixture": 25, "hazard_frame": 50, "forecast_seconds": 3,
        "default_10_row_confusion": report["planning_confusion"],
        "sparse_source_position_50_in_3_selected_rows": sparse["planning_confusion"],
        "one_row_censored_window_confusion": censored["planning_confusion"],
    }

    original_step = ResponsiveGPTService.step
    results["raw_invalid_citation_counter"] = {}
    for cached in (False, True):
        def step(service, *args, **kwargs):
            answer = original_step(service, *args, **kwargs)
            answer.decision["used_evidence_ids"] = ["synthetic-invalid-id"]
            service.llm.last_cache_hit = cached
            return answer
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            summary, clip, adapter, sequence, _, _ = workflow.fixture(root)
            with patch.object(ResponsiveGPTService, "step", step):
                output = workflow.NativeRunWorkflowTests()._run(
                    root / "run", "responsivegpt_full", summary, clip, adapter, sequence, risk_only=True)
            results["raw_invalid_citation_counter"]["cache_hit_branch" if cached else "fresh_branch"] = {
                "injected_invalid_native_answers": 6,
                "reported_raw_invalid_count": output["global_rag"]["native_decisions"]["raw_invalid_count"],
            }

    template = json.loads((ROOT / "src/responsivegpt/data/profiles/aggressive.json").read_text(encoding="utf-8"))
    learner, profile = LayeredProfileLearner(), deepcopy(template)
    trigger = TriggerEvent(trigger_id="synthetic", trigger_type="compliance_violation", level="frame",
                           source="llm", activated=True, score=1., reason="synthetic probe",
                           action="apply_guardrail", action_value=1., target_layer="global")
    for _ in range(20):
        profile = learner.apply(profile, [trigger], {}, {})
    materialized = materialize_profile_for_scene(profile, SimpleNamespace(scene_type="highD", event_type=None))
    results["profile_base_scene_divergence"] = {
        "initial_base_risk": template["global"]["risk_sensitivity"],
        "base_after_20_synthetic_triggers": profile["global"]["risk_sensitivity"],
        "effective_highD_risk": materialized["global"]["risk_sensitivity"],
        "scope": "Synthetic mechanism probe, not empirical driver performance",
    }

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "ind.csv"
        fields = ["frame", "trackId", "is_ego", "xCenter", "yCenter", "xVelocity", "yVelocity", "class"]
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerow(dict(zip(fields, [0, 1, 1, 0, 0, 0, 0, "car"])))
            writer.writerow(dict(zip(fields, [0, 2, 0, 10, 0, 10, 0, "car"])))
        adapter = InDSceneSequenceAdapter(str(path))
        adapter.validate_schema()
        scene = next(adapter.iter_scenes())
        safety = compute_frame_safety_metrics(scene, thresholds_for_dataset("ind"))
        results["ind_receding_actor_fallback"] = {
            "description": "ego stationary at x=0; actor at x=10 moving away at +10 m/s; optional relative speed column absent",
            "correct_signed_radial_closing_speed": -10., "adapter_relative_speed": scene.rel_speed_mps,
            "reported_ttc": safety.ttc_s, "unsafe_ttc": safety.unsafe_ttc,
        }

    missing = "__audit_nonexistent_profile_20261024__.json"
    if not (Path.cwd() / missing).exists():
        try:
            JsonProfileRepository(missing)
        except OSError as exc:
            results["relative_profile_path"] = {"error": type(exc).__name__, "message": str(exc)}
    return results


def no_network(*args, **kwargs):
    raise RuntimeError("Network disabled for code architecture audit")


def main():
    static = inventory()
    log = io.StringIO()
    with patch.object(socket.socket, "connect", no_network), patch.object(socket, "create_connection", no_network), \
            redirect_stdout(log), redirect_stderr(log):
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
        result = unittest.TextTestRunner(stream=log, verbosity=1).run(suite)
        observations = probes()
    (OUT / "offline_verification.log").write_text(log.getvalue(), encoding="utf-8")
    report = {"audit_date": "2026-10-24", "business_code_modified": False,
              "model_requests": 0, "network_blocked": True, "source_inventory": static,
              "unittest": {"run": result.testsRun, "failures": len(result.failures),
                           "errors": len(result.errors), "skipped": len(result.skipped),
                           "passed": result.wasSuccessful()}, "synthetic_probes": observations}
    write_json("verification.json", report)
    print(json.dumps({"unittest": report["unittest"], "synthetic_probes": observations}, ensure_ascii=False, indent=2))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
