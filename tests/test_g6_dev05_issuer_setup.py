import os
import stat
import subprocess
import sys

import pytest
from cryptography.hazmat.primitives import serialization
from scripts import g6_dev05_issuer_setup as issuer


def test_local_creation_and_resume(tmp_path):
    vault = tmp_path.resolve()/"operator"
    password = lambda:b"ephemeral test only"
    unexpected = lambda:pytest.fail("unexpected password prompt")
    raw = issuer.local_authority(vault,password,unexpected)
    folder = vault/"authority"
    assert stat.S_IMODE(folder.stat().st_mode)==0o700
    private = folder/issuer.PRIVATE
    encrypted = private.read_bytes()
    assert encrypted.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----")
    assert stat.S_IMODE(private.stat().st_mode)==0o600
    assert serialization.load_pem_private_key(encrypted,password()).public_key().public_bytes_raw()==raw
    assert len(raw)==32 and raw==(folder/issuer.PUBLIC).read_bytes()
    assert issuer.local_authority(vault,unexpected,password)==raw
    with pytest.raises(ValueError):
        issuer.local_authority(vault,unexpected,lambda:b"incorrect")
    (folder/issuer.PUBLIC).write_bytes(b"x"*32)
    with pytest.raises(ValueError,match="mismatch"):
        issuer.local_authority(vault,unexpected,password)
    assert private.read_bytes()==encrypted


@pytest.mark.parametrize("fault",["unsafe_mode","redirected","incomplete"])
def test_unsafe_local_state_is_not_repaired(tmp_path,fault):
    vault = tmp_path.resolve()/"operator"
    vault.mkdir(mode=0o700)
    if fault=="unsafe_mode":
        vault.chmod(0o755)
    elif fault=="redirected":
        (vault/"authority").symlink_to(tmp_path,target_is_directory=True)
    else:
        (vault/"authority").mkdir(mode=0o700)
    with pytest.raises((ValueError,OSError)):
        issuer.local_authority(vault,lambda:pytest.fail("unexpected generation"),lambda:pytest.fail("unexpected unlock"))
    assert not (vault/"authority"/issuer.PRIVATE).exists()


@pytest.mark.skipif(sys.platform!="darwin",reason="exercises macOS system utilities")
def test_public_install_without_privileges(tmp_path,monkeypatch):
    # Substitute only the root owner and sudo. Real mktemp/tee/link act inside the test folder.
    dest = tmp_path.resolve()/"public"/"dev05-authority.pub"
    directory,public = issuer.directory,issuer.public_bytes
    monkeypatch.setattr(issuer,"directory",lambda p,uid,mode:directory(p,os.getuid(),mode))
    monkeypatch.setattr(issuer,"public_bytes",lambda p,uid:public(p,os.getuid()))
    monkeypatch.setattr(issuer,"sudo",lambda *a,**kw:subprocess.run(a,check=True,**kw))
    raw = bytes(range(32))
    issuer.install(raw,dest)
    assert dest.read_bytes()==raw and stat.S_IMODE(dest.stat().st_mode)==0o444
    inode = dest.stat().st_ino
    issuer.install(raw,dest)
    with pytest.raises(ValueError,match="refusing to replace"):
        issuer.install(b"x"*32,dest)
    assert dest.stat().st_ino==inode and list(dest.parent.iterdir())==[dest]
    dest.unlink()
    dest.symlink_to(tmp_path/"deliberately-missing")
    with pytest.raises(OSError):
        issuer.install(raw,dest)
    assert dest.is_symlink() and not dest.exists()
    dest.unlink()

    def racing_admin(*args,**kw):
        if args[0]=="/bin/link":
            dest.write_bytes(b"r"*32)
        return subprocess.run(args,check=True,**kw)

    monkeypatch.setattr(issuer,"sudo",racing_admin)
    with pytest.raises(subprocess.CalledProcessError):
        issuer.install(raw,dest)
    assert dest.read_bytes()==b"r"*32 and list(dest.parent.iterdir())==[dest]


def test_setup_refuses_noninteractive_use(monkeypatch):
    monkeypatch.setattr(sys,"argv",["issuer","setup"])
    monkeypatch.setattr(sys.stdin,"isatty",lambda:False)
    monkeypatch.setattr(issuer,"local_authority",lambda *_:pytest.fail("unexpected key generation"))
    with pytest.raises(ValueError,match="terminal"):
        issuer.main()
