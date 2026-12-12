import fcntl
import os
from types import SimpleNamespace

import pytest

from responsivegpt.interface import g6_dev05_operator as op
from tests.test_g6_dev05_operator import console


@pytest.mark.parametrize("rc",[0,44,1])
def test_saved_password_only_reads_registered_item(monkeypatch,rc):
    monkeypatch.setattr(op.sys,"platform","darwin")
    key = bytes(range(32))
    def lookup(cmd,**options):
        assert cmd == ["/usr/bin/security","find-generic-password","-s",
                       "ResponsiveGPT.DEV05.evaluator","-a",op.owner.digest(key),"-w"]
        assert options["stdin"] == op.subprocess.DEVNULL and options["stderr"] == op.subprocess.DEVNULL
        return SimpleNamespace(returncode=rc,stdout=b"test-only\n")
    monkeypatch.setattr(op.subprocess,"run",lookup)
    if rc==1:
        with pytest.raises(op.Refused,match="owner Keychain unavailable"):
            op.saved_password("evaluator",key)
    else:
        assert op.saved_password("evaluator",key) == (None if rc==44 else b"test-only")


def test_busy_owner_refuses_before_secrets(console):
    invoke,root,prompts = console
    fd = os.open(root.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        assert invoke("run",code=1)["reason"] == "another DEV-05 owner command is active"
        assert not prompts and not root.exists()
    finally:
        os.close(fd)
