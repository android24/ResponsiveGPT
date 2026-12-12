"""Check added lines for credentials, reporting only the affected paths."""

import hashlib
import os
import re
import subprocess
import sys


ASSIGNMENT = re.compile(
    rb"""(?:JIEKOU_API_KEY|OPENAI_API_KEY|API_KEY|ACCESS_TOKEN|AUTH_TOKEN|PASSWORD|PRIVATE_KEY)"""
    rb"""[^:=]{0,40}[:=]\s*["']?[A-Za-z0-9_./+=-]{16,}"""
)
PRIVATE_KEY = re.compile(rb"BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY")

# Offline mock assignments reviewed at cb2b6ba4e32. Bind each exception to
# its path and the SHA-256 of the entire source line including its line ending.
REVIEWED_FIXTURES = {
    "src/responsivegpt/experiments/verify_dilu_legacy.py": {
        "548ba1afeac23a97aa758e1fc793d05251b0712b06c15f41206d06fafa905655",
    },
    "tests/remediation_pipeline_fixture.py": {
        "8f28c47cf270deddd5504cef5095e4e980d12e5f91194b624737981fe9e273e3",
    },
    "tests/test_action_workflow.py": {
        "3ffefecef36845a4468057edd32f4a91afd724e4f8f2c4f7c2fc2f0743f0c94a",
        "99ea5b183f8a592a52e12f19a47cb1710bde7e09d69fc9bfa028c06457e810ea",
    },
    "tests/test_backbone_probe.py": {
        "f3fcc3ef4a85fe273191b4e313f8506e53479413794c067f67d8bc7d5de316da",
    },
    "tests/test_cloud_environment_flow.py": {
        "f02f198d34106206a93f8ca56f72aa5068559be555d003038dfc4c3c2541fec5",
    },
    # Loopback SDK test with a literal non-key, archived with its source line intact.
    **dict.fromkeys((
        "tests/test_g6_sdk_release.py",
        "docs/verification/20261206_g6_dev05_sdk_supervisor_v1/before/test_g6_sdk_release.py.txt",
        "docs/verification/20261208_g6_dev05_prod_handoff_v1/before/test_g6_sdk_release.py.txt",
        "docs/verification/20261208_g6_dev05_prod_handoff_v1/source/test_g6_sdk_release.py.txt",
    ), frozenset({"963727a77a370506b4a27d644237b6888ea31448ab1d706543db5c3b37445c9b"})),
}


def check(revision_range):
    command = [
        "git", "diff", "--no-ext-diff", "--no-textconv", "--no-color",
        "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", "-U0", revision_range,
    ]
    path = "<unknown>"
    in_hunk = False
    flagged = set()
    with subprocess.Popen(command, stdout=subprocess.PIPE) as diff:
        for line in diff.stdout:
            if line.startswith(b"diff --git "):
                path = "<unknown>"
                in_hunk = False
            elif not in_hunk and line.startswith(b"+++ "):
                name = line[4:].rstrip(b"\n").split(b"\t", 1)[0]
                path = os.fsdecode(name[2:] if name.startswith(b"b/") else name)
            elif line.startswith(b"@@ "):
                in_hunk = True
            elif in_hunk and line.startswith(b"+"):
                source = line[1:]
                if PRIVATE_KEY.search(source):
                    flagged.add(path)
                elif ASSIGNMENT.search(source):
                    if hashlib.sha256(source).hexdigest() not in REVIEWED_FIXTURES.get(path, ()):
                        flagged.add(path)
        if diff.wait():
            sys.exit("pre-push blocked: unable to inspect the outgoing diff")
    if flagged:
        print("pre-push blocked: possible credentials in the following files:", file=sys.stderr)
        print(*sorted(flagged), sep="\n", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(check(sys.argv[1]))
