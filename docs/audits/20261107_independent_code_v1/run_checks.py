"""Read-only business-code audit. No credentials, model calls, or real data."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import types
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
os.environ["MPLCONFIGDIR"] = "/private/tmp/responsivegpt-audit-20261107-mpl"
os.environ["MPLBACKEND"] = "Agg"
sys.dont_write_bytecode = True


def write(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot():
    files = sorted(set(ROOT.glob("src/**/*.py")) | set(ROOT.glob("tests/*.py"))
                   | set(ROOT.glob("scripts/*.py")))
    write("source-snapshot.json", {str(p.relative_to(ROOT)): sha(p) for p in files})
    controls = [ROOT / "AGENTS.md", *sorted((ROOT / "docs/plans/20261028_execution").glob("*"))]
    write("control-inputs.json", {str(p.relative_to(ROOT)): sha(p) for p in controls if p.is_file()})
    old = [p for p in (ROOT / "docs/audits").rglob("*")
           if p.is_file() and HERE not in p.parents and "__pycache__" not in p.parts]
    write("prior-audit-snapshot.json", {str(p.relative_to(ROOT)): sha(p) for p in old})
    write("environment.json", {"python": sys.version, "executable": sys.executable,
          "platform": platform.platform(), "timezone_for_report": "Asia/Shanghai",
          "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
          "scope": "working tree including existing modifications; synthetic offline only"})
    (HERE / "git-status-before.txt").write_text(subprocess.check_output(
        ["git", "status", "--short"], cwd=ROOT, text=True))


def block_network(*args, **kwargs):
    raise AssertionError("Audit blocks all real socket connections")


def tests():
    # This repository has no tests/__init__.py. Bind its namespace explicitly
    # so an unrelated site-packages/tests package cannot shadow sibling imports.
    package = types.ModuleType("tests")
    package.__path__ = [str(ROOT / "tests")]
    sys.modules["tests"] = package
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py")
    stream = io.StringIO()
    output = io.StringIO()
    with patch.object(socket.socket, "connect", block_network), \
            patch.object(socket.socket, "connect_ex", block_network), \
            patch("socket.create_connection", block_network), \
            contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    (HERE / "offline-tests.log").write_text(stream.getvalue() + "\nCAPTURED OUTPUT\n" + output.getvalue())
    write("offline-tests.json", {"run": result.testsRun, "failures": len(result.failures),
          "errors": len(result.errors), "skipped": len(result.skipped),
          "success": result.wasSuccessful(), "network": "real socket connections blocked"})
    print(json.dumps(json.loads((HERE / "offline-tests.json").read_text())))
    return 0 if result.wasSuccessful() else 1


def gates():
    records = []
    for suffix in ([], ["--before", "G1"], ["--before", "G2"]):
        cmd = ["python3", "scripts/check_route_acceptance.py", *suffix]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        records.append({"command": cmd, "exit_code": r.returncode, "stdout": r.stdout, "stderr": r.stderr})
    write("gate-checks.json", records)
    print(json.dumps([{"command": r["command"], "exit_code": r["exit_code"]} for r in records]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["snapshot", "tests", "gates"])
    mode = parser.parse_args().mode
    sys.exit({"snapshot": snapshot, "tests": tests, "gates": gates}[mode]())
