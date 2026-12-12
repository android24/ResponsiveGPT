"""Subprocess entry for the disconnected native supervisor qualification only."""
from pathlib import Path
import socket
import sys


def main(argv):
    from scripts.audit_g6_dev05_evaluator_handoff import guard
    # Only multiprocessing's local pipe construction is needed. Never connect or bind.
    sys.addaudithook(lambda e,a: None if e=="socket.__new__" and a[1]==socket.AF_UNIX else guard(e,a))
    from scripts.g6_dev05_sdk_supervisor import stage_probe
    from tests.test_g6_sdk_release import exercise_local_sdk
    packet, digest, sid = argv
    stage_probe(Path(packet),digest,sid,exercise_local_sdk)


if __name__=="__main__":
    main(sys.argv[1:])
