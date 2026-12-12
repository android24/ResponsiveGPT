"""Interactive macOS owner onboarding. No grant, batch, network client or signing action."""
import argparse
from getpass import GetPassWarning, getpass
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
import sys
import warnings

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


VAULT = Path.home()/".responsivegpt-signing"
ANCHOR = Path("/etc").resolve()/"responsivegpt"/"dev05-authority.pub"
PUBLIC = "authority.pub"
PRIVATE = "authority.encrypted.pem"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def directory(path, uid, forbidden):
    st = path.lstat()
    require(path==path.resolve() and stat.S_ISDIR(st.st_mode) and st.st_uid==uid
            and not st.st_mode & forbidden, f"Unsafe directory: {path}")


def public_bytes(path, uid):
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        st = os.fstat(stream.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==uid and not st.st_mode & 0o022,
                f"Unsafe public file: {path}")
        raw = stream.read(33)
    require(len(raw)==32,"Expected a raw 32-byte Ed25519 public key")
    return raw


def prompt(prompt_text):
    with warnings.catch_warnings():
        warnings.simplefilter("error",GetPassWarning)
        return getpass(prompt_text)


def secret():
    first = prompt("为新的部署私钥设置口令（至少 12 个字符，不回显）：")
    require(len(first)>=12 and first==prompt("再次输入私钥口令："),"口令过短或两次输入不一致")
    return first.encode("utf-8")


def local_authority(vault, ask, unlock):
    uid = os.getuid()
    vault.mkdir(mode=0o700,exist_ok=True)
    directory(vault,uid,0o077)
    folder = vault/"authority"
    if os.path.lexists(folder):
        directory(folder,uid,0o077)
        raw = public_bytes(folder/PUBLIC,uid)
        fd = os.open(folder/PRIVATE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as stream:
            st = os.fstat(stream.fileno())
            require(stat.S_ISREG(st.st_mode) and st.st_uid==uid and not st.st_mode & 0o077
                    and 0<st.st_size<=8192,"Incomplete or unsafe private-key file; refusing to replace it")
            key = ser.load_pem_private_key(stream.read(8193),password=unlock())
        require(isinstance(key,Ed25519PrivateKey) and key.public_key().public_bytes_raw()==raw,
                "Local key pair mismatch; refusing installation")
        return raw
    password = ask()
    key = Ed25519PrivateKey.generate()
    encrypted = key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.BestAvailableEncryption(password))
    raw = key.public_key().public_bytes_raw()
    folder.mkdir(mode=0o700)  # Exclusive; never resume partial key creation.
    for name,data in ((PRIVATE,encrypted),(PUBLIC,raw)):
        fd = os.open(folder/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    return raw


def sudo(*args, **kwargs):
    return subprocess.run(["/usr/bin/sudo","--",*map(str,args)],check=True,**kwargs)


def install(raw, target):
    parent = target.parent
    if not os.path.lexists(parent):
        sudo("/bin/mkdir","-m","0755",parent)
    directory(parent,0,0o022)
    if os.path.lexists(target):
        require(public_bytes(target,0)==raw,"Different installed authority; refusing to replace it")
        return
    # Stage only the already-validated public bytes. link(2) cannot replace a competing install.
    name = sudo("/usr/bin/mktemp",parent/".dev05-public.XXXXXXXX",stdout=subprocess.PIPE,text=True).stdout.strip()
    tmp = Path(name)
    require(tmp.parent==parent and tmp.name.startswith(".dev05-public."),"Unexpected temporary path")
    try:
        sudo("/usr/bin/tee",tmp,input=raw,stdout=subprocess.DEVNULL)
        sudo("/bin/chmod","0444",tmp)
        require(public_bytes(tmp,0)==raw,"Admin-staged public key differs")
        sudo("/bin/link",tmp,target)
    finally:
        sudo("/bin/unlink",tmp)


def status(expected=None):
    # Use the same verifier as the supervisor, not just a matching filename.
    from scripts.g6_dev05_production_handoff import deployment_key
    actual = sha256(deployment_key()).hexdigest()
    if expected is not None:
        require(actual==expected,"Installed authority fingerprint differs")
    print("INSTALLED_PUBLIC_KEY_ONLY SHA256="+actual)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("setup","status"))
    parser.add_argument("--expect-sha256",help="optional independently recorded fingerprint for status")
    args = parser.parse_args()
    if args.action=="status":
        status(args.expect_sha256)
        return
    require(args.expect_sha256 is None and sys.platform=="darwin" and os.geteuid()!=0 and
            sys.stdin.isatty() and sys.stderr.isatty(),"Run setup yourself in a macOS terminal, without sudo")
    if os.path.lexists(ANCHOR.parent):
        directory(ANCHOR.parent,0,0o022)
    if os.path.lexists(ANCHOR):
        # Never create a second identity to replace an installation.
        directory(VAULT,os.getuid(),0o077)
        directory(VAULT/"authority",os.getuid(),0o077)
        raw = public_bytes(VAULT/"authority"/PUBLIC,os.getuid())
        status(sha256(raw).hexdigest())
        return
    raw = local_authority(VAULT,secret,lambda:prompt("输入已有私钥的口令以校验公钥：").encode("utf-8"))
    fingerprint = sha256(raw).hexdigest()
    print(f"本地公钥：{VAULT/'authority'/PUBLIC}\nSHA256={fingerprint}\n安装位置：{ANCHOR}")
    if not os.path.lexists(ANCHOR):
        print("请先保存指纹和加密私钥的安全备份。只安装公钥，不签发任何实验授权。")
        if input("确认安装请输入指纹前 12 位；直接回车只保留本地密钥：").strip()!=fingerprint[:12]:
            print("LOCAL_KEY_ONLY: 未安装")
            return
        install(raw,ANCHOR)
    status(fingerprint)


if __name__=="__main__":
    try:
        main()
    except (OSError,TypeError,ValueError,GetPassWarning,EOFError,subprocess.CalledProcessError) as exc:
        raise SystemExit(f"配置未完成：{exc}")
