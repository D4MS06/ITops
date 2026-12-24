#!/usr/bin/python3 -I
"""Managed OpenSSH accounts. Enrollment and revocation accept only scoped ITops keys."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path("/var/lib/itops-ssh")
HELPER = Path("/usr/local/sbin/itops-account")
ENROLL = "itops-enroll"
SUDO = Path("/etc/sudoers.d")
ADMIN = re.compile(r"ia-[a-z0-9-]{1,10}-[a-f0-9]{16}")
COLLECT = re.compile(r"ic-[a-z0-9-]{1,10}-[a-f0-9]{16}")
STANDARD = re.compile(r"it-[a-z0-9-]{1,10}-[a-f0-9]{16}")
# Previously shipped helper with the same account/forced-command protocol.
PREVIOUS_HELPER = "9bcffb49f9dc8d3d5528831390279f42a431c84df236d97e17b713cec38c449d"


KNOWN_HELPERS = {
    "da71e02a4a2bad551658da861624de2d9cf2b29d5231ae4ed1f69e28cd0b63fa",
    PREVIOUS_HELPER, "72edee12af2788cd0f00c3d86d7bb3878d5efe0dca42d59f2321a95605cfe07d",
    "7cd63a80c540ab32ab58cbe2d45de50de1570b705ecfd4f2938eb6e9d303ed30",
    "b9b87885c43bea217205c840b29567a181320556ed8ccaf854bb5cca66c2f94a",
}


def require(ok):
    if not ok:
        raise ValueError("Access denied")


def validate_key(key):
    kind, encoded = key.split()
    raw = base64.b64decode(encoded, validate=True)
    require(kind == "ssh-ed25519" and len(raw) == 51 and raw[:19] == b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20")
    require(key == kind + " " + encoded)


def authorized_line(login, key, allow_admin):
    validate_key(key)
    if login == ENROLL:
        options = f'restrict,command="/usr/bin/sudo -n {HELPER} --enroll"'
    elif COLLECT.fullmatch(login) and allow_admin:
        options = f'restrict,command="/usr/bin/sudo -n {HELPER} --collect"'
    elif ADMIN.fullmatch(login) and allow_admin:
        options = f'restrict,pty,command="/usr/bin/sudo -n {HELPER} --admin"'
    else:
        require(STANDARD.fullmatch(login))
        options = "restrict,pty"
    return (options + " " + key + "\n").encode("ascii")


def safe_directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)


def fixed_file(path, data, mode=0o644):
    # Never overwrite an existing account, key, sudo rule or program.
    safe_directory(path.parent)
    if path.exists():
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1)
        require(not info.st_mode & 0o022 and info.st_size <= 65536)
        existing = path.read_bytes()
        compatible = path == HELPER and hashlib.sha256(existing).hexdigest() in KNOWN_HELPERS
        require(existing == data or compatible)
        if compatible and existing != data:
            replace_managed(path, existing, data, mode)
            return
        # Restore missing permissions only on recognized root-owned ITops files.
        if stat.S_IMODE(info.st_mode) != mode:
            os.chmod(path, mode)
        return
    with path.open("xb") as output:
        output.write(data)
        os.fchmod(output.fileno(), mode)


def sudo_line(login, action):
    return f"{login} ALL=(root) NOPASSWD: {HELPER} --{action}\n".encode("ascii")


def sudo_rule(login, action):
    safe_directory(SUDO)
    line = sudo_line(login, action)
    with tempfile.NamedTemporaryFile(dir=SUDO, prefix=".itops-") as candidate:
        candidate.write(line)
        candidate.flush()
        subprocess.run(["/usr/sbin/visudo", "-cf", candidate.name], check=True, stdout=subprocess.DEVNULL)
    fixed_file(SUDO / ("itops-" + login), line, 0o440)


def ensure_account(login, key, allow_admin):
    import pwd
    line = authorized_line(login, key, allow_admin)
    home = ROOT / login
    marker = "ITops managed SSH"
    try:
        user = pwd.getpwnam(login)
    except KeyError:
        require(not home.exists())
        subprocess.run(["/usr/sbin/useradd", "-M", "-U", "-d", str(home), "-c", marker,
                        "-s", "/bin/bash", "-p", "*", login], check=True)
        user = pwd.getpwnam(login)
    require(user.pw_uid != 0 and user.pw_dir == str(home) and user.pw_gecos == marker)
    require(user.pw_shell == "/bin/bash" and os.getgrouplist(login, user.pw_gid) == [user.pw_gid])
    for directory in (home, home / ".ssh"):
        directory.mkdir(mode=0o755, exist_ok=True)
        safe_directory(directory)
    fixed_file(home / ".ssh" / "authorized_keys", line)
    if login == ENROLL:
        sudo_rule(login, "enroll")
    elif COLLECT.fullmatch(login):
        sudo_rule(login, "collect")
    elif ADMIN.fullmatch(login):
        sudo_rule(login, "admin")
    else:
        work = home / "work"
        if not work.exists():
            work.mkdir(mode=0o700)
            os.chown(work, user.pw_uid, user.pw_gid)


def managed_bytes(path):
    safe_directory(path.parent)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return b""
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1)
    require(not info.st_mode & 0o022 and info.st_size <= 1048576)
    return path.read_bytes()


def replace_managed(path, previous, data, mode):
    require(len(data) <= 1048576)
    out = tempfile.NamedTemporaryFile(dir=path.parent, prefix="itops-", delete=False)
    temp = Path(out.name)
    try:
        with out:
            # pmxcfs fixes permissions under priv/ and may reject chmod.
            if stat.S_IMODE(os.fstat(out.fileno()).st_mode) != mode:
                os.fchmod(out.fileno(), mode)
            out.write(data)
        require(managed_bytes(path) == previous)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def check_standalone(pve):
    require(not (pve / "corosync.conf").exists())
    members = json.loads((pve / ".members").read_text())
    check_members(members)


def check_members(members):
    require(isinstance(members, dict) and set(members) == {"nodename", "version"})
    require(isinstance(members["nodename"], str) and members["nodename"].strip())
    require(type(members["version"]) is int)


def root_path():
    # A cluster-wide file is never an acceptable destination for a per-host grant.
    pve = Path("/etc/pve")
    if pve.exists():
        check_standalone(pve)
    folder = Path("/root/.ssh")
    safe_directory(Path("/root"))
    safe_directory(folder)
    path = folder / "authorized_keys"
    if path.is_symlink():
        require(pve.exists() and path.resolve(strict=True) == pve / "priv/authorized_keys")
        path = path.resolve(strict=True)
    return path


def native_line(login, key, source):
    import ipaddress
    validate_key(key)
    require(login == ENROLL or ADMIN.fullmatch(login))
    command = "--native-enroll" if login == ENROLL else "--native-admin"
    options = "restrict" if login == ENROLL else "restrict,pty"
    return (f'{options},from="{ipaddress.ip_address(source)}",command="{HELPER} {command}" '
            f'{key} itops:{login}\n').encode("ascii")


def root_key(login, key, source, remove=False):
    path = root_path()
    original = managed_bytes(path)
    line = native_line(login, key, source)
    matches = [item for item in original.splitlines(keepends=True)
               if key.encode().split()[1] in item.split() or item.rstrip().endswith(b" itops:" + login.encode())]
    require(not matches or matches == [line])
    if remove and matches:
        replace_managed(path, original, original.replace(line, b"", 1), 0o600)
    elif not remove and not matches:
        prefix = b"\n" if original and not original.endswith(b"\n") else b""
        replace_managed(path, original, original + prefix + line, 0o600)
    require((line in managed_bytes(path).splitlines(keepends=True)) == (not remove))


def revoke_account(login, key):
    # Refuse to remove any unmanaged file, even one containing the same public key.
    expected = authorized_line(login, key, True)
    home = ROOT / login
    if not home.exists():
        return
    safe_directory(home)
    folder = home / ".ssh"
    if not folder.exists():
        return
    path = folder / "authorized_keys"
    existing = managed_bytes(path)
    if existing:
        require(existing == expected)
        path.unlink()
    require(not managed_bytes(path))


def enroll(request, allow_admin, source=None):
    require(isinstance(request, list) and len(request) in (2, 3))
    remove = len(request) == 3
    require(not remove or request[0] == "revoke")
    login, public = request[-2:]
    require(isinstance(login, str) and (STANDARD.fullmatch(login) or ADMIN.fullmatch(login) or (not source and COLLECT.fullmatch(login))))
    validate_key(public)
    revoked = ROOT / ("revoked-" + hashlib.sha256(public.encode()).hexdigest())
    if remove:
        fixed_file(revoked, b"revoked\n")
    else:
        require(not revoked.exists())
    if source and ADMIN.fullmatch(login):
        require(allow_admin or remove)
        root_key(login, public, source, remove)
    elif remove:
        revoke_account(login, public)
    else:
        ensure_account(login, public, allow_admin)


def remove_managed_login(login, key):
    import pwd
    require(login == ENROLL or STANDARD.fullmatch(login) or ADMIN.fullmatch(login) or COLLECT.fullmatch(login))
    home = ROOT / login
    try:
        user = pwd.getpwnam(login)
    except KeyError:
        user = None
    if user:
        require(user.pw_uid != 0 and user.pw_gecos == "ITops managed SSH" and user.pw_dir == str(home))
        require(user.pw_shell == "/bin/bash" and os.getgrouplist(login, user.pw_gid) == [user.pw_gid])
    if key:
        revoke_account(login, key)
    if SUDO.exists() and (login == ENROLL or ADMIN.fullmatch(login) or COLLECT.fullmatch(login)):
        rule = SUDO / ("itops-" + login)
        if rule.exists():
            action = "collect" if COLLECT.fullmatch(login) else "enroll" if login == ENROLL else "admin"
            require(managed_bytes(rule) == sudo_line(login, action))
            rule.unlink()
    if home.exists():
        safe_directory(home)
        for directory in (home / ".ssh", home / "work"):
            if directory.exists():
                require(stat.S_ISDIR(directory.lstat().st_mode))
                directory.rmdir()  # Never recursively remove user data.
        require(not any(home.iterdir()))
    if user:
        subprocess.run(["/usr/sbin/userdel", login], check=True)
    if home.exists():
        home.rmdir()


def withdraw(payload, peer):
    import fcntl
    keys = payload["keys"]
    native = payload["root_keys"]
    require(isinstance(keys, dict) and ENROLL in keys and type(native) is bool)
    for login, public in keys.items():
        require(login == ENROLL or STANDARD.fullmatch(login) or ADMIN.fullmatch(login) or COLLECT.fullmatch(login))
        validate_key(public)
    if native:
        require(len(peer) == 4)
        root_path()
    if not ROOT.exists():
        require(not HELPER.exists())
        if native:
            require(not any(k.encode().split()[1] in managed_bytes(root_path()).split() for k in keys.values()))
        return
    safe_directory(ROOT)
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if HELPER.exists():
            existing = managed_bytes(HELPER)
            require(existing == Path(__file__).read_bytes().replace(b"\r\n", b"\n")
                    or hashlib.sha256(existing).hexdigest() in KNOWN_HELPERS)
        # Revoke the enrollment capability first. A retry uses the separate preparation account.
        for login in sorted(keys, key=lambda value: value != ENROLL):
            if native and (login == ENROLL or ADMIN.fullmatch(login)):
                root_key(login, keys[login], peer[0], remove=True)
            else:
                remove_managed_login(login, keys[login])
        # A previous individual revocation can leave a locked account without its key.
        for path in ROOT.iterdir():
            if (ADMIN.fullmatch(path.name) or STANDARD.fullmatch(path.name) or COLLECT.fullmatch(path.name)) and path.name not in keys:
                safe_directory(path)
                require(not (path / ".ssh" / "authorized_keys").exists())
                remove_managed_login(path.name, None)
        for path in ROOT.iterdir():
            if path.name in ("allow-admin", "allow-collect"):
                require(managed_bytes(path) == b"enabled\n")
            elif re.fullmatch(r"revoked-[a-f0-9]{64}", path.name):
                require(managed_bytes(path) == b"revoked\n")
            else:
                require(path.name == "lock")
                continue
            path.unlink()
        if HELPER.exists():
            require(managed_bytes(HELPER) == existing)
            HELPER.unlink()
        (ROOT / "lock").unlink()
        ROOT.rmdir()


def collection_operation(request):
    """Fixed operations only. Never accept an executable, shell text, ACL or file path."""
    require(isinstance(request, dict))
    op = request["op"]
    if op == "probe":
        return "ITops-collection-v1"
    require(not Path("/etc/pve/corosync.conf").exists())
    output = {"capture_output": True, "timeout": 10, "check": True, "text": True,
              "stdin": subprocess.DEVNULL, "cwd": "/"}
    if op == "version":
        return subprocess.run(["/usr/bin/pveversion"], **output).stdout.strip()
    if op == "certificate":
        path = Path("/etc/pve/local/pveproxy-ssl.pem")
        if not path.is_file() or not path.stat().st_size:
            path = Path("/etc/pve/local/pve-ssl.pem")
        return subprocess.run(["/usr/bin/openssl", "x509", "-in", str(path), "-outform", "PEM"], **output).stdout

    def pve(*args):
        return subprocess.run(["/usr/sbin/pveum", *args], **output).stdout

    user, marker = request["user"], request["marker"]
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,59}@pve", user))
    require(re.fullmatch(r"ITops-[a-f0-9]{32}", marker))
    fmt = ("--output-format", "json")
    users = json.loads(pve("user", "list", *fmt))
    require(isinstance(users, list))
    matches = [u for u in users if u["userid"] == user]
    if op == "available":
        require(not matches)
        return "OK"
    if op == "create":
        require(not matches)
        pve("user", "add", user, "--comment", marker)
        return "OK"
    require(len(matches) == 1 and matches[0].get("comment") == marker)
    role = ("--roles", "PVEAuditor", "--propagate", "1")
    if op == "grant":
        pve("acl", "modify", "/", "--users", user, *role)
        return "OK"
    token = request["token"]
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,59}", token))
    if op == "issue":
        return pve("user", "token", "add", user, token, "--privsep", "1", "--comment", marker, *fmt)
    tokens = json.loads(pve("user", "token", "list", user, *fmt))
    require(any(t["tokenid"] == token and t.get("comment") == marker and t.get("privsep") == 1 for t in tokens))
    if op == "grant-token":
        pve("acl", "modify", "/", "--tokens", user + "!" + token, *role)
    elif op == "remove":
        pve("user", "token", "remove", user, token)
    else:
        require(op == "check")
    return "OK"


def main(args):
    import fcntl

    require(os.geteuid() == 0)
    os.umask(0o022)
    caller = os.environ.get("SUDO_USER", "")
    peer = os.environ.get("SSH_CONNECTION", "").split()
    os.environ.clear()
    os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    if args == ["--withdraw"]:
        withdraw(json.loads(sys.stdin.readline(1048576)), peer)
        return
    if args == ["--standard-only"]:
        accounts = json.loads(sys.stdin.readline(65536))
        require(isinstance(accounts, dict) and 0 < len(accounts) <= 256)
        for login, public in accounts.items():
            require(STANDARD.fullmatch(login))
            validate_key(public)
        ROOT.mkdir(mode=0o755, exist_ok=True)
        safe_directory(ROOT)
        with (ROOT / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for login, public in accounts.items():
                enroll([login, public], False)
        return
    if args in (["--install"], ["--install", "--allow-admin"], ["--install", "--allow-collect"], ["--install-native"]):
        public = sys.stdin.readline(512).strip()
        validate_key(public)
        ROOT.mkdir(mode=0o755, exist_ok=True)
        safe_directory(ROOT)
        with (ROOT / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args == ["--install-native"]:
                root_path()
            fixed_file(HELPER, Path(__file__).read_bytes().replace(b"\r\n", b"\n"), 0o755)
            if args == ["--install-native"]:
                require(len(peer) == 4)
                root_key(ENROLL, public, peer[0])
                return
            ensure_account(ENROLL, public, False)
            if "--allow-collect" in args:
                fixed_file(ROOT / "allow-collect", b"enabled\n")
            if "--allow-admin" in args:
                fixed_file(ROOT / "allow-admin", b"enabled\n")
        return
    safe_directory(ROOT)
    allow_admin = (ROOT / "allow-admin").is_file()
    if args == ["--collect"]:
        require((ROOT / "allow-collect").is_file() and COLLECT.fullmatch(caller) and not sys.stdin.isatty())
        with (ROOT / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            print(json.dumps(collection_operation(json.loads(sys.stdin.readline(2048)))))
        return
    native = args in (["--native-admin"], ["--native-enroll"])
    if native:
        require(len(peer) == 4)
        root_path()
    if args in (["--admin"], ["--native-admin"]):
        require(sys.stdin.isatty() and (native or (allow_admin and ADMIN.fullmatch(caller))))
        os.chdir("/root")
        print("ITOPS-ROOT-READY", flush=True)
        os.execve("/bin/bash", ["-bash"], dict(os.environ, HOME="/root", USER="root", LOGNAME="root",
                                              TERM="xterm-256color", SUDO_USER=caller))
    require(native or (args == ["--enroll"] and caller == ENROLL))
    request = json.loads(sys.stdin.readline(512))
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        require(HELPER.exists() and (ROOT / "lock").exists())
        if isinstance(request, list) and len(request) == 2 and COLLECT.fullmatch(str(request[0])):
            require(not native and (ROOT / "allow-collect").is_file())
            enroll(request, True)
        else:
            enroll(request, native or allow_admin, peer[0] if native else None)
    print("OK")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        sys.exit("ITops SSH configuration refused.")
