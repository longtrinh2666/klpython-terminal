# ==============================================================================
# KLPYTHON TERMINAL KERNEL 1.3.0
# ==============================================================================
import ast
import atexit
import codecs
import getpass
import hashlib
import hmac
import shutil
import importlib
import importlib.util
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import time
import env
from datetime import datetime

WORKER_FLAG = "--worker"
SENTINEL = "@@KLJSON@@"


# ==============================================================================
# Jail worker. Defined first and run before anything heavy is imported, so a
# worker starts fast and never sees the kernel's own state.
# ==============================================================================
_EXEC_EVENTS = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
    "os.startfile", "os.fork", "os.forkpty", "os.kill", "os.killpg",
    "_winapi.CreateProcess", "_winapi.TerminateProcess", "_winapi.OpenProcess",
    "pty.spawn", "webbrowser.open",
})
_NET_EVENTS = frozenset({
    "socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg",
    "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex",
    "socket.gethostbyaddr", "socket.getnameinfo", "socket.getservbyname",
    "socket.getservbyport", "socket.sethostname",
})
_NET_PREFIXES = ("http.client.", "urllib.", "smtplib.", "ftplib.", "poplib.",
                 "imaplib.", "telnetlib.", "nntplib.", "ssl.")
_ALWAYS_BLOCKED = frozenset({
    "gc.get_objects", "gc.get_referrers", "gc.get_referents",  # reach the hook's closure
    "os.symlink", "os.link", "_winapi.CreateJunction",        # links would defeat path checks
})
_REGISTRY_READ = frozenset({
    "OpenKey", "OpenKeyEx", "QueryValue", "QueryValueEx", "QueryInfoKey",
    "EnumKey", "EnumValue", "ExpandEnvironmentStrings", "CloseKey",
})
# event -> indexes of the arguments that are paths being modified
_WRITE_PATH_EVENTS = {
    "os.remove": (0,), "os.rmdir": (0,), "os.rename": (0, 1), "os.mkdir": (0,),
    "os.chmod": (0,), "os.chown": (0,), "os.truncate": (0,), "os.utime": (0,),
    "os.mkfifo": (0,), "os.mknod": (0,), "os.setxattr": (0,), "os.removexattr": (0,),
    "shutil.copyfile": (1,), "shutil.copymode": (1,), "shutil.copystat": (1,),
    "shutil.copytree": (1,), "shutil.move": (0, 1), "shutil.rmtree": (0,),
    "shutil.chown": (0,), "shutil.make_archive": (0,), "shutil.unpack_archive": (1,),
    "sqlite3.connect": (0,),
}
_READ_PATH_EVENTS = {
    "os.listdir": (0,),
    "os.scandir": (0,),
}
_DESTRUCTIVE = frozenset({"os.remove", "os.rmdir", "os.rename", "shutil.rmtree", "shutil.move"})


def _jail_install(policy):
    """Install the audit hook. Hooks cannot be removed once added."""
    _os = os
    realpath = _os.path.realpath
    normcase = _os.path.normcase
    commonpath = _os.path.commonpath
    fspath = _os.fspath
    fsdecode = _os.fsdecode
    write_fd = _os.write
    hard_exit = _os._exit

    perms = frozenset(policy["perms"])
    hint = policy.get("hint", "")
    write_roots = tuple(normcase(realpath(p)) for p in policy["write"])
    read_any = bool(policy.get("read_any", False))
    read_roots = tuple(normcase(realpath(p)) for p in policy.get("read", []))
    deny_read = tuple(normcase(realpath(p)) for p in policy.get("deny_read", []))
    deny_write = tuple(normcase(realpath(p)) for p in policy.get("deny_write", []))
    null_paths = frozenset(normcase(p) for p in
                           ("nul", "/dev/null", "/dev/tty", "/dev/stdout", "/dev/stderr", _os.devnull))
    write_flags = (getattr(_os, "O_WRONLY", 1) | getattr(_os, "O_RDWR", 2) |
                   getattr(_os, "O_APPEND", 8) | getattr(_os, "O_CREAT", 0x100) |
                   getattr(_os, "O_TRUNC", 0x200))

    def die(msg):
        try:
            write_fd(2, ("kernel: permission denied: " + msg + "\n").encode("utf-8", "replace"))
        except Exception:
            pass
        hard_exit(126)

    def need(perm, what):
        if perm not in perms:
            die(f"{what}: permission '{perm}' is not granted ({hint})")

    def inside(path, roots):
        for r in roots:
            try:
                if commonpath((path, r)) == r:
                    return True
            except ValueError:  # different drives
                continue
        return False

    def to_path(p):
        if isinstance(p, bytes):
            p = fsdecode(p)
        raw = fspath(p)
        return raw, normcase(realpath(raw))

    def check_write(p, what, destructive=False):
        if isinstance(p, int):
            return
        try:
            raw, norm = to_path(p)
        except (TypeError, ValueError):
            return
        if normcase(raw) in null_paths:
            return
        if deny_write and (norm in deny_write or inside(norm, deny_write)):
            die(f"{what} '{raw}': protected by the kernel")
        if not inside(norm, write_roots):
            die(f"{what} '{raw}' outside the permission ")
        if destructive and norm in write_roots:
            die(f"{what} '{raw}' the root's home itself cannot be removed or renamed")

    def check_read(p, what):
        if isinstance(p, int):
            return
        try:
            raw, norm = to_path(p)
        except (TypeError, ValueError):
            return
        if deny_read and (norm in deny_read or inside(norm, deny_read)):
            die(f"{what} '{raw}' this location is private to the kernel")
        if read_any:
            return
        if not inside(norm, read_roots + write_roots):
            die(f"{what} '{raw}' reading outside the root is disabled (etc/jail.json)")

    def hook(event, args):
        if event == "open":
            path = args[0]
            mode = args[1] if len(args) > 1 else None
            flags = args[2] if len(args) > 2 else None
            write = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                    (isinstance(flags, int) and bool(flags & write_flags))
            if write:
                check_write(path, "write")
            else:
                check_read(path, "read")
            return

        idx = _WRITE_PATH_EVENTS.get(event)
        if idx is not None:
            for i in idx:
                if i < len(args):
                    check_write(args[i], event, destructive=(event in _DESTRUCTIVE))
            return
        r_idx = _READ_PATH_EVENTS.get(event)
        if r_idx is not None:
            for i in r_idx:
                if i < len(args):
                    check_read(args[i], event)
            return

        if event in _ALWAYS_BLOCKED:
            die(f"{event}")
        if event in _EXEC_EVENTS:
            need("exec", event)
        elif event in _NET_EVENTS or event.startswith(_NET_PREFIXES):
            need("net", event)
        elif event.startswith("ctypes.") or event == "os.add_dll_directory":
            need("native", event)
        elif event.startswith("winreg."):
            if event[7:].split("/")[0] not in _REGISTRY_READ:
                need("registry", event)

    sys.addaudithook(hook)


def _worker_main(job_path):
    import inspect  # imported before the jail is installed
    with open(job_path, "r", encoding="utf-8") as f:
        job = json.load(f)

    sys.dont_write_bytecode = True
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    os.chdir(job["cwd"])
    _jail_install(job["policy"])  # everything below runs confined

    mode = job["mode"]
    code = 0

    def load(path, name):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    
    # Install KLPython VFS inside this worker only.
    vfs_path = os.path.join(
        job["env"]["LIB_DIR"],
        "kl_os.py"
    )

    vfs_module = load(vfs_path, "_kl_os")
    vfs_module.install(job["env"]["ROOT_DIR"])
    
    def register(module, commands, env):
        # Pick the call by signature. Catching TypeError would run register() twice
        # when its own body raises TypeError after doing part of its work.
        fn = module.register
        takes_env = True
        try:
            params = list(inspect.signature(fn).parameters.values())
            positional = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
            takes_env = any(p.kind == p.VAR_POSITIONAL for p in params) or len(positional) >= 2
        except (TypeError, ValueError):
            pass
        if takes_env:
            fn(commands, env)
        else:
            fn(commands)

    if mode == "probe":
        results = {}
        for i, path in enumerate(job["files"]):
            rec = {}
            try:
                module = load(path, f"klprobe_{i}")
                if not hasattr(module, "register"):
                    results[path] = {"error": "no register() entry point", "commands": []}
                    continue
                register(module, rec, job["env"])
                results[path] = {"error": None, "commands": sorted(str(k) for k in rec)}
            except BaseException as e:  # noqa: BLE001 - report any failure of the pack
                results[path] = {"error": f"{type(e).__name__}: {e}", "commands": []}
        sys.stdout.write("\n" + SENTINEL + json.dumps(results) + "\n")
        return

    if mode == "cmd":
        def stub_for(name):
            def stub(args):
                print(f"{name}: cannot be called from inside another package")
            return stub

        commands = {n: stub_for(n) for n in job["names"]}
        try:
            module = load(job["pack"], "klpack")
            register(module, commands, job["env"])
            func = commands.get(job["cmd"])
            if func is None:
                print(f"{job['cmd']}: package does not provide this command")
                sys.exit(1)
            func(job["args"])
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        except KeyboardInterrupt:
            code = 130
        except Exception as e:  # noqa: BLE001
            print(f"{job['cmd']}: {type(e).__name__}: {e}")
            code = 1
        sys.exit(code)

    if mode == "script":
        script = job["script"]
        sys.argv = [script] + list(job["args"])
        sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
        import runpy
        try:
            runpy.run_path(script, run_name="__main__")
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        except KeyboardInterrupt:
            code = 130
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            code = 1
        sys.exit(code)


if __name__ == "__main__" and len(sys.argv) >= 3 and sys.argv[1] == WORKER_FLAG:
    _worker_main(sys.argv[2])
    sys.exit(0)


# ==============================================================================
# Kernel starts here
# ==============================================================================
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_HOME = os.path.join(ROOT_DIR, "root")
BIN_DIR = os.path.join(ROOT_DIR, "usr", "bin")
LIB_DIR = os.path.join(ROOT_DIR, "usr", "lib")
HOME_DIR = os.path.join(ROOT_DIR, "home")
TMP_DIR = os.path.join(ROOT_DIR, "tmp")
TMP_RUN_DIR = os.path.join(TMP_DIR, ".run")        # job files, kernel only
TMP_PROBE_DIR = os.path.join(TMP_DIR, ".probe")    # scratch space for package probes
ETC_DIR = os.path.join(ROOT_DIR, "etc")
CACHE_DIR = os.path.join(ROOT_DIR, "var", "cache")
LOG_DIR = os.path.join(ROOT_DIR, "var", "log")
MIRROR_DIR = os.path.join(ETC_DIR, "mirror")
MIRROR_LIST_PATH = os.path.join(MIRROR_DIR, "mirror.txt")
PERMS_PATH = os.path.join(ETC_DIR, "permissions.json")
USERS_PATH = os.path.join(ETC_DIR, "passwd.json")  # accounts and password hashes, kernel only
JAIL_CONF_PATH = os.path.join(ETC_DIR, "jail.json")
INDEX_PATH = os.path.join(CACHE_DIR, "pack_index.json")
PACKLIST_PATH = os.path.join(CACHE_DIR, "pack_list.json")
BS_LOG_DIR = os.path.join(LOG_DIR, "kernel", "BS")
LAST_LOG_PATH = os.path.join(BS_LOG_DIR, "last-logs.txt")
ARCHIVE_KEEP = 10
PROBE_TIMEOUT = 60
MAX_LOOPS = 10000

ver = "1.3.0"
run = True
username = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
SYSTEM = platform.system()
ENV = {
    "ver": ver,
    "ROOT_DIR": ROOT_DIR,
    "ROOT_HOME": ROOT_HOME,
    "BIN_DIR": BIN_DIR,
    "LIB_DIR": LIB_DIR,
    "ETC_DIR": ETC_DIR,
    "CACHE_DIR": CACHE_DIR,
    "LOG_DIR": LOG_DIR,
    "username": username,
}

OFFICIAL_MIRROR_URL = (
    "https://raw.githubusercontent.com/longtrinh2666/klpython-terminal/"
    "refs/heads/mirror/mirror.json"
)

KNOWN_PERMS = {
    "net": "access the network",
    "exec": "start other programs (they run outside the jail)",
    "native": "load native libraries with ctypes (can bypass the jail)",
    "registry": "modify the Windows registry",
}


# ------------------------------------------------------------------------------
# Dependencies
# ------------------------------------------------------------------------------
def _needed_modules():
    mods = {
        "Crypto": "pycryptodome",
        "argon2": "argon2-cffi",
        "psutil": "psutil",
        "speedtest": "speedtest-cli",
        "requests": "requests",
    }
    if SYSTEM == "Windows":
        mods["curses"] = "windows-curses"
        mods["pyreadline3"] = "pyreadline3"
    else:
        mods["curses"] = None
        mods["readline"] = None
    return mods


def ensure_dependencies():
    missing = {m: p for m, p in _needed_modules().items() if importlib.util.find_spec(m) is None}
    if not missing:
        return

    unfixable = [m for m, p in missing.items() if p is None]
    if unfixable:
        print("kernel: fatal: missing system modules (cannot be installed with pip): "
              + ", ".join(unfixable))
        sys.exit(1)

    pkgs = sorted(set(missing.values()))
    print("kernel: missing Python packages: " + ", ".join(pkgs))
    while True:
        ans = input("kernel: install them now? [y/n]: ").strip().lower()
        if ans == "n":
            print("kernel: cannot continue without required packages")
            sys.exit(1)
        if ans == "y":
            break
        print("kernel: please answer 'y' or 'n'")
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", *pkgs], check=True)
        importlib.invalidate_caches()
    except Exception as e:
        print(f"kernel: fatal: package installation failed: {e}")
        sys.exit(1)


ensure_dependencies()

import requests  # noqa: E402

try:
    import readline  # Linux / macOS
except ImportError:
    import pyreadline3 as readline  # Windows

if SYSTEM == "Windows":
    histfile = os.path.join(os.environ.get("TEMP", ROOT_DIR), "myshell_history.txt")
else:
    histfile = os.path.join("/tmp", "myshell_history.txt")
try:
    readline.read_history_file(histfile)
except Exception:
    pass
atexit.register(lambda: readline.write_history_file(histfile))

if os.name == "nt":
    os.system("")  # enable ANSI escape sequences in cmd / PowerShell


# ==============================================================================
# Logger: systemd-style console output, dmesg-style log files
# ==============================================================================
COLOR_ENABLED = sys.stdout.isatty()
_BOOT_T0 = time.monotonic()
_log_files = []
_archive_path = None

_LEVELS = {
    "OK":   ("  OK  ", "32"),
    "INFO": (" INFO ", "36"),
    "WARN": (" WARN ", "33"),
    "FAIL": ("FAILED", "31"),
    "DENY": (" DENY ", "1;31"),
}


def _prune_archives():
    try:
        files = sorted(f for f in os.listdir(BS_LOG_DIR)
                       if f.startswith("boot-") and f.endswith(".log"))
        for old in files[:-ARCHIVE_KEEP]:
            try:
                os.remove(os.path.join(BS_LOG_DIR, old))
            except OSError:
                pass
    except OSError:
        pass


def close_logging():
    for f in _log_files:
        try:
            f.close()
        except Exception:
            pass
    _log_files.clear()


def init_logging():
    global _archive_path, _BOOT_T0
    close_logging()
    _BOOT_T0 = time.monotonic()
    try:
        os.makedirs(BS_LOG_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        _archive_path = os.path.join(BS_LOG_DIR, f"boot-{stamp}.log")
        for path in (LAST_LOG_PATH, _archive_path):
            _log_files.append(open(path, "w", encoding="utf-8"))
        header = (
            f"# KLPython BS log | {datetime.now().isoformat(timespec='seconds')}\n"
            f"# kernel={ver} | host={platform.node()} | "
            f"os={platform.system()} {platform.release()} | python={platform.python_version()}\n"
        )
        for f in _log_files:
            f.write(header)
            f.flush()
        _prune_archives()
    except Exception as e:
        print(f"[ WARN ] bs.log: cannot open log files: {e}")


def flog(level, unit, msg):
    """Write to the log files only."""
    line = f"[{time.monotonic() - _BOOT_T0:12.6f}] [{level:<4}] [{unit}] {msg}\n"
    for f in _log_files:
        try:
            f.write(line)
            f.flush()
        except Exception:
            pass


def klog(level, unit, msg):
    """Print to the console and write to the log files."""
    inner, color = _LEVELS.get(level, ("  ??  ", "0"))
    tag = f"[\033[{color}m{inner}\033[0m]" if COLOR_ENABLED else f"[{inner}]"
    print(f"{tag} {unit}: {msg}")
    flog(level, unit, msg)


# ==============================================================================
# Small JSON helpers
# ==============================================================================
def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ==============================================================================
# Pack metadata (read statically, the pack is never executed to get it)
# ==============================================================================
def _norm_perms(value):
    if isinstance(value, str):
        items = re.split(r"[\s,]+", value.strip())
    elif isinstance(value, (list, tuple, set)):
        items = [str(x) for x in value]
    else:
        items = []
    here = SYSTEM.lower()
    out = []
    for item in items:
        name, _, plat = item.partition(":")  # "native:windows" applies to Windows only
        if plat and plat.lower() != here:
            continue
        if name in KNOWN_PERMS and name not in out:
            out.append(name)
    return out


def read_pack_meta(path):
    """Return (meta, error). Parsing only, no code from the pack is run."""
    meta = {"author": "unknown", "version": "n/a", "description": "n/a", "permissions": []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except SyntaxError as e:
        return meta, f"syntax error: {e.msg} (line {e.lineno})"
    except (OSError, UnicodeDecodeError) as e:
        return meta, f"unreadable: {e}"

    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        key = node.targets[0].id
        if key == "cfs_author":
            key = "author"
        if key not in meta:
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            continue
        meta[key] = _norm_perms(value) if key == "permissions" else str(value)
    return meta, None


_RISKY_IMPORTS = {"subprocess", "socket", "ctypes", "cffi", "urllib", "requests", "http",
                  "ftplib", "smtplib", "shutil", "pickle", "multiprocessing", "winreg"}


def static_notes(path):
    """Advisory list of risky constructs. Information only, never a gate."""
    notes = set()
    try:
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] in _RISKY_IMPORTS:
                    notes.add(f"imports {a.name.split('.')[0]}")
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in _RISKY_IMPORTS:
                notes.add(f"imports {node.module.split('.')[0]}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("eval", "exec", "compile", "__import__"):
                notes.add(f"calls {node.func.id}()")
    return sorted(notes)


def _stem(fname):
    s = re.sub(r"-\d+(?:\.\d+)*\.py$", "", fname)
    return s if s != fname else (fname[:-3] if fname.endswith(".py") else fname)


# ==============================================================================
# Permissions store and jail policy
# ==============================================================================
def load_permissions():
    data = _load_json(PERMS_PATH, {})
    return data if isinstance(data, dict) else {}


def save_permissions(data):
    _save_json(PERMS_PATH, data)


# ==============================================================================
# Accounts: users, passwords, su and sudo
#
#   * etc/users.json holds the accounts and PBKDF2 password hashes. Workers can
#     neither read nor write it; only kernel builtins (passwd, adduser...) do.
#   * A normal user can write only inside its own home and its own temp folder,
#     and cannot read other users' homes or root's home.
#   * root can write anywhere inside the kernel tree (system files) but, like
#     everyone, never outside it.
#   * root has NO password until 'passwd' is run for it. While that is the case,
#     any user can 'su' to root, so the separation between users is only advisory.
# ==============================================================================
NAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,30}$")
PBKDF2_ITERATIONS = 200_000
SUDO_TTL = 300  # seconds a successful sudo password stays valid
SESSION = {"user": None, "effective": None, "stack": []}
SUDO_CACHE = {}
BASE_ENV = dict(ENV)
BASE_OS_ENV = dict(os.environ)


def load_users():
    data = _load_json(USERS_PATH, {})
    users = data.get("users") if isinstance(data, dict) else None
    if not isinstance(users, dict):
        users = {}

    if "root" not in users:
        users["root"] = {
            "uid": 0,
            "home": "root",
            "hash": None,
            "sudo": True,
            "locked": True
        }

    return users


def save_users(users):
    os.makedirs(os.path.dirname(USERS_PATH), exist_ok=True)
    tmp = USERS_PATH + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "users": users}, f, indent=2)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, USERS_PATH)


def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password, stored):
    try:
        algo, iters, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, AttributeError):
        return False


def is_root_user(name, users=None):
    users = users or load_users()
    return users.get(name, {}).get("uid") == 0


def user_home(name, users=None):
    users = users or load_users()
    return os.path.join(ROOT_DIR, *users[name]["home"].split("/"))


def user_tmp(name):
    return os.path.join(TMP_DIR, name)


def effective_user():
    return SESSION["effective"]


def ensure_user_dirs(name):
    os.makedirs(user_home(name), exist_ok=True)
    os.makedirs(user_tmp(name), exist_ok=True)


def _apply_session(name):
    """Give the shell the environment, variables and working directory of `name`."""
    users = load_users()
    ensure_user_dirs(name)
    home = user_home(name, users)
    ENV.clear()
    ENV.update(BASE_ENV)
    os.environ.clear()
    os.environ.update(BASE_OS_ENV)
    ENV.update({"username": name, "USER": name, "HOME": home})
    os.environ.update({"USER": name, "USERNAME": name, "LOGNAME": name, "HOME": home})
    os.chdir(home)


def start_session(name):
    SESSION["user"] = SESSION["effective"] = name
    SESSION["stack"] = []
    SUDO_CACHE.clear()
    _apply_session(name)


def push_session(name):
    SESSION["stack"].append({"user": SESSION["user"], "env": dict(ENV),
                             "osenv": dict(os.environ), "cwd": os.getcwd()})
    SESSION["user"] = SESSION["effective"] = name
    _apply_session(name)


def pop_session():
    frame = SESSION["stack"].pop()
    ENV.clear()
    ENV.update(frame["env"])
    os.environ.clear()
    os.environ.update(frame["osenv"])
    SESSION["user"] = SESSION["effective"] = frame["user"]
    try:
        os.chdir(frame["cwd"])
    except OSError:
        os.chdir(user_home(frame["user"]))


def read_password(prompt):
    try:
        return getpass.getpass(prompt)
    except (EOFError, KeyboardInterrupt):
        print()
        return None


_DUMMY_HASH = []


def check_password(name, prompt):
    """Ask for the password of `name` (3 tries).

    An account with no password is locked: it still asks, and every answer fails,
    so nobody can tell a locked account from a wrong password.
    """
    rec = load_users().get(name)
    if rec is None:
        return False
    stored = rec.get("hash")
    for attempt in range(3):
        pw = read_password(prompt)
        if pw is None:
            return False
        if stored is not None:
            if verify_password(pw, stored):
                return True
        else:
            if not _DUMMY_HASH:
                _DUMMY_HASH.append(hash_password(os.urandom(8).hex()))
            verify_password(pw, _DUMMY_HASH[0])  # same cost as a real check
        flog("WARN", "auth", f"failed password attempt for '{name}'" + (" (locked account)" if stored is None else ""))
        print("Sorry, try again." if attempt < 2 else "Authentication failed.")
        time.sleep(1)
    return False


def ask_new_password():
    for _ in range(3):
        pw1 = read_password("New password: ")
        if pw1 is None:
            return None
        if len(pw1) < 1:
            print("Password must be at least 4 characters.")
            continue
        pw2 = read_password("Retype new password: ")
        if pw2 is None:
            return None
        if pw1 != pw2:
            print("Sorry, passwords do not match.")
            continue
        return pw1
    return None


def name_problem(name, users):
    if not NAME_RE.match(name):
        return "use 1-31 characters: lowercase letters, digits, '_' or '-', starting with a letter or '_'"
    if name in users:
        return "that user already exists"
    if name in _WIN_RESERVED or name in ("nobody", "daemon", "system"):
        return "that name is reserved"
    return None


def create_user(name, password, sudo=False):
    users = load_users()
    uid = max([r.get("uid", 0) for r in users.values()] + [999]) + 1
    users[name] = {"uid": uid, "home": f"home/{name}", "hash": hash_password(password), "sudo": bool(sudo)}
    save_users(users)
    ensure_user_dirs(name)
    flog("INFO", "auth", f"account '{name}' created (uid {uid}, sudo={bool(sudo)})")


def first_boot_setup():
    """No regular account yet: ask for a name and password and create the first one."""
    users = load_users()
    if any(n != "root" for n in users):
        return False
    print("\nFirst-time setup: there are no user accounts yet.")
    print("Create the first account. It is allowed to use 'sudo'.\n")
    while True:
        try:
            name = input("Username: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(1)
        problem = name_problem(name, users)
        if problem:
            print(f"Invalid username: {problem}.")
            continue
        break
    pw = ask_new_password()
    if pw is None:
        print("Setup cancelled.")
        sys.exit(1)
    create_user(name, pw, sudo=True)
    klog("OK", "auth", f"account '{name}' created")
    print("root is locked until a password is set. Run 'sudo passwd' to unlock it.\n")
    start_session(name)
    return True


def login():
    for _ in range(3):
        try:
            name = input(f"{platform.node()} login: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(0)
        users = load_users()
        if name in users:
            if check_password(name, "Password: "):
                flog("INFO", "auth", f"login: {name}")
                start_session(name)
                return
        else:
            read_password("Password: ")  # same prompt for unknown users
            time.sleep(1)
        print("Login incorrect")
        # People often type their password at the username prompt: only log names that exist.
        flog("WARN", "auth", f"login failed for '{name}'" if name in users else "login failed for an unknown user")
    print("Too many failed attempts.")
    sys.exit(1)


def require_root(what):
    if is_root_user(effective_user()):
        return True
    print(f"{what}: permission denied (root required, try 'sudo {what}')")
    flog("DENY", "auth", f"{SESSION['user']}: '{what}' refused, root required")
    return False


# ==============================================================================
# Jail configuration and per-user policy
# ==============================================================================
def load_jail_conf():
    conf = {"writable": [], "read_anywhere": False, "read_extra": [],
            "timeout_seconds": 0, "memory_mb": 2048, "output_mb": 16}
    data = _load_json(JAIL_CONF_PATH, {})
    if isinstance(data, dict):
        for key in conf:
            if key in data:
                conf[key] = data[key]
    return conf


def build_policy(perms, hint, probe=False):
    """What the audit hook enforces for the current effective user.

    root   : may write anywhere in the kernel tree (system files), never outside it
    others : may write only in their home and temp folder, and cannot read other homes
    probe  : package probes run with a scratch folder and no access to any home
    """
    conf = load_jail_conf()
    users = load_users()
    user = effective_user()
    if user is None and not probe:
        raise RuntimeError("no active session")

    read = [ROOT_DIR, sys.prefix, sys.base_prefix, sys.exec_prefix]
    read += [p for p in sys.path if p and os.path.exists(p)]
    read += [p for p in conf["read_extra"] if isinstance(p, str)]
    protected = [USERS_PATH, TMP_RUN_DIR, JAIL_CONF_PATH]  # nobody but the kernel touches these

    if probe:
        write = [TMP_PROBE_DIR]
        deny_read = protected + [LOG_DIR, PERMS_PATH]
        deny_read += [user_home(n, users) for n in users] + [user_tmp(n) for n in users]
    elif is_root_user(user, users):
        write = [ROOT_DIR] + [p for p in conf["writable"] if isinstance(p, str)]
        deny_read = list(protected)
    else:
        write = [user_home(user, users), user_tmp(user)]
        deny_read = protected + [LOG_DIR, PERMS_PATH]
        deny_read += [user_home(n, users) for n in users if n != user]
        deny_read += [user_tmp(n) for n in users if n != user]

    return {
        "perms": list(perms),
        "hint": hint,
        "write": write,
        "read": read,
        "deny_read": deny_read,
        "deny_write": protected,
        "read_any": bool(conf["read_anywhere"]),
    }


def kernel_can_read(path):
    """The same read rules the jail applies, for builtins that run inside the kernel."""
    pol = build_policy([], "")

    def norm(p):
        return os.path.normcase(os.path.realpath(p))

    target = norm(path)

    def inside(root):
        r = norm(root)
        try:
            return os.path.commonpath((target, r)) == r
        except ValueError:
            return False

    if any(inside(d) for d in pol["deny_read"]):
        return False
    if pol["read_any"]:
        return True
    return any(inside(r) for r in pol["read"] + pol["write"])


# ==============================================================================
# Worker launcher
# ==============================================================================
_SECRET_RE = re.compile(r"(TOKEN|SECRET|PASSW|API[_-]?KEY|CREDENTIAL|PRIVATE[_-]?KEY)", re.I)
EXEC_LOG_LIMIT = 20000


def _child_env(temp=None):
    temp = temp or TMP_DIR
    os.makedirs(temp, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not _SECRET_RE.search(k)}
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = temp
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["KLPYTHON_JAIL"] = "1"
    return env


def _kill_tree(pid):
    """Kill a process and everything it started."""
    try:
        import psutil
        parent = psutil.Process(pid)
        victims = parent.children(recursive=True) + [parent]
        for v in victims:
            try:
                v.kill()
            except psutil.Error:
                pass
    except Exception:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def _watchdog(proc, state, stop, timeout, memory_mb):
    """Enforce the wall-clock and memory limits from a helper thread."""
    psproc = None
    if memory_mb:
        try:
            import psutil
            psproc = psutil.Process(proc.pid)
        except Exception:
            psproc = None
    started = time.monotonic()
    while not stop.wait(0.25):
        if timeout and time.monotonic() - started > timeout:
            state["reason"] = (124, f"exceeded the time limit ({timeout}s)")
        elif psproc is not None:
            try:
                rss = psproc.memory_info().rss
                for child in psproc.children(recursive=True):
                    rss += child.memory_info().rss
                if rss > memory_mb * 1024 * 1024:
                    state["reason"] = (125, f"exceeded the memory limit ({memory_mb} MB)")
            except Exception:
                pass
        if "reason" in state:
            _kill_tree(proc.pid)
            return


def run_worker(job, stream=True, timeout=None):
    """Run a job in a confined child process. Returns (exit_code, output_text).

    Limits (etc/jail.json): timeout_seconds, memory_mb, output_mb. A job that
    breaks one is killed together with everything it started; exit code 124 is a
    timeout and 125 a memory/output limit. `timeout` overrides the config value.
    """
    import threading
    conf = load_jail_conf()
    limit_time = timeout if timeout is not None else int(conf.get("timeout_seconds") or 0)
    limit_mem = int(conf.get("memory_mb") or 0)
    limit_out = int(conf.get("output_mb") or 0) * 1024 * 1024

    os.makedirs(TMP_RUN_DIR, exist_ok=True)
    fd, job_path = tempfile.mkstemp(prefix="job-", suffix=".json", dir=TMP_RUN_DIR)
    out = []
    size = 0
    total = 0
    state = {}
    stop = threading.Event()
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(job, f)
        argv = [sys.executable, "-u", "-B", "-E", "-X", "utf8",
                os.path.abspath(__file__), WORKER_FLAG, job_path]
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env=_child_env(job.get("temp")), cwd=job["cwd"])
        watcher = threading.Thread(target=_watchdog, args=(proc, state, stop, limit_time, limit_mem),
                                   daemon=True)
        watcher.start()
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while True:
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                total += len(chunk)
                if limit_out and total > limit_out and "reason" not in state:
                    state["reason"] = (125, f"exceeded the output limit ({limit_out // 1048576} MB)")
                    _kill_tree(proc.pid)
                    break
                text = decoder.decode(chunk)
                if stream:
                    sys.stdout.write(text)
                    sys.stdout.flush()
                if size < EXEC_LOG_LIMIT or not stream:
                    out.append(text)
                    size += len(text)
        except KeyboardInterrupt:
            print()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                _kill_tree(proc.pid)
        finally:
            stop.set()
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _kill_tree(proc.pid)
            rc = -9
        if "reason" in state:
            code, why = state["reason"]
            print(f"\nkernel: terminated: {why}")
            flog("DENY", "bs.limit", why)
            rc = code
        return rc, "".join(out)
    finally:
        stop.set()
        try:
            os.remove(job_path)
        except OSError:
            pass


# ==============================================================================
# Package index (which command lives in which pack)
# ==============================================================================
PACKS = {}            # fname -> {"path", "meta", "commands", "error"}
COMMAND_OWNER = {}    # command -> fname
BUILTINS = {}         # command -> callable(args)
AVAILABLE_PACKS = {}  # fname -> download URL (from mirrors)
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def all_command_names():
    return sorted(set(BUILTINS) | set(COMMAND_OWNER))


def _probe_run(files):
    """One jailed probe worker for several packs. Returns (results or None, failure detail)."""
    os.makedirs(TMP_PROBE_DIR, exist_ok=True)
    job = {
        "mode": "probe", "files": files, "env": dict(BASE_ENV), "cwd": TMP_PROBE_DIR,
        "temp": TMP_PROBE_DIR, "policy": build_policy([], "probe", probe=True),
    }
    rc, out = run_worker(job, stream=False, timeout=PROBE_TIMEOUT)
    for line in reversed(out.splitlines()):
        if line.startswith(SENTINEL):
            try:
                return json.loads(line[len(SENTINEL):]), ""
            except ValueError:
                break
    if rc == 124:
        return None, f"probe timed out after {PROBE_TIMEOUT}s (endless loop while importing?)"
    lines = [l for l in out.strip().splitlines() if l.strip() and not l.startswith("kernel: terminated")]
    return None, lines[-1] if lines else f"exit status {rc}"


def probe_packs(files):
    """Learn which commands each pack registers, by importing it inside the jail.

    All packs are probed in one worker first (fast). If that worker dies or hangs,
    the packs are probed one by one so a single bad pack cannot take the others down.
    """
    results, detail = _probe_run(files)
    if results is not None:
        return results
    if len(files) == 1:
        return {files[0]: {"error": f"probe failed: {detail}", "commands": []}}

    klog("WARN", "bs.index", f"probe of {len(files)} packages failed ({detail}); probing one by one")
    merged = {}
    for path in files:
        one, why = _probe_run([path])
        merged.update(one if one is not None else
                      {path: {"error": f"probe failed: {why}", "commands": []}})
    return merged


def load_bin_commands(sync=True, retry_failed=False):
    """Scan usr/bin, probe changed packs, rebuild the command table.

    Probe results (including failures) are cached per file by mtime and size, so a
    broken pack is not re-probed, and cannot stall boot again, until the file changes.
    retry_failed=True ignores cached failures (used by 'bin reload').
    """
    init_logging()
    klog("INFO", "bs.core", f"KLPython Bin Service starting (kernel {ver}, jail edition)")
    for d in (BIN_DIR, ROOT_HOME, HOME_DIR, TMP_DIR, TMP_RUN_DIR, TMP_PROBE_DIR, ETC_DIR, CACHE_DIR):
        os.makedirs(d, exist_ok=True)
    if not os.path.exists(JAIL_CONF_PATH):
        try:
            _save_json(JAIL_CONF_PATH, {"writable": [], "read_anywhere": False, "read_extra": [],
                                        "timeout_seconds": 0, "memory_mb": 2048, "output_mb": 16})
        except OSError:
            pass

    PACKS.clear()
    COMMAND_OWNER.clear()
    klog("INFO", "bs.jail", f"root's home: {ROOT_HOME}")

    if sync:
        load_mirrors()
    else:
        if not AVAILABLE_PACKS:
            load_cached_packlist()
        klog("INFO", "bs.mirror",
             f"offline: {len(AVAILABLE_PACKS)} packages in the cached list (run 'bin update' to refresh)")

    cache = _load_json(INDEX_PATH, {})
    cache = cache if isinstance(cache, dict) else {}
    new_cache = {}
    todo = []

    for fname in sorted(os.listdir(BIN_DIR)):
        if not fname.endswith(".py"):
            continue
        path = os.path.join(BIN_DIR, fname)
        meta, err = read_pack_meta(path)
        try:
            st = os.stat(path)
            stamp = [st.st_mtime_ns, st.st_size]
        except OSError:
            continue
        PACKS[fname] = {"path": path, "meta": meta, "commands": [], "error": err}
        if err:
            continue
        entry = cache.get(fname)
        if entry and entry.get("stamp") == stamp and (entry.get("error") is None or not retry_failed):
            PACKS[fname]["commands"] = entry.get("commands", [])
            PACKS[fname]["error"] = entry.get("error")
            new_cache[fname] = entry
        else:
            todo.append((fname, path, stamp))

    if todo:
        klog("INFO", "bs.index", f"probing {len(todo)} new or changed package(s) in the jail")
        results = probe_packs([p for _, p, _ in todo])
        for fname, path, stamp in todo:
            res = results.get(path, {"error": "no probe result", "commands": []})
            PACKS[fname]["commands"] = res["commands"]
            PACKS[fname]["error"] = res["error"]
            new_cache[fname] = {"stamp": stamp, "commands": res["commands"], "error": res["error"]}
    try:
        _save_json(INDEX_PATH, new_cache)
    except OSError:
        pass

    granted_all = load_permissions()
    loaded = failed = warned = 0
    for fname in sorted(PACKS):
        pack = PACKS[fname]
        if pack["error"]:
            klog("FAIL", "bs.load", f"{fname}: {pack['error']}")
            failed += 1
            continue

        usable = []
        for cmd in pack["commands"]:
            if cmd in BUILTINS:
                flog("INFO", "bs.load", f"{fname}: '{cmd}' is a kernel builtin, package copy ignored")
            elif cmd in COMMAND_OWNER:
                klog("WARN", "bs.load", f"{fname}: '{cmd}' already provided by {COMMAND_OWNER[cmd]}, skipped")
            else:
                COMMAND_OWNER[cmd] = fname
                usable.append(cmd)
        if not usable:
            flog("INFO", "bs.load", f"{fname}: superseded by kernel builtins, nothing to load")
            continue

        asked = pack["meta"]["permissions"]
        missing = [p for p in asked if p not in granted_all.get(fname, [])]
        if missing:
            klog("WARN", "bs.guard",
                 f"{fname}: wants {', '.join(missing)} (not granted, run 'bin allow {_stem(fname)}')")
            warned += 1
        klog("OK", "bs.load", f"{fname}: {', '.join(sorted(usable))} (jailed, author={pack['meta']['author']})")
        loaded += 1

    klog("INFO", "bs.core",
         f"summary: packages={loaded} commands={len(COMMAND_OWNER)} builtins={len(BUILTINS)} "
         f"needing-grant={warned} failed={failed}")
    klog("OK", "bs.core", "bin service ready")
    klog("INFO", "bs.log", f"log file: {LAST_LOG_PATH}")
    if _archive_path:
        klog("INFO", "bs.log", f"archive: {_archive_path}")


def reload_bin(sync=False, retry_failed=False):
    load_bin_commands(sync=sync, retry_failed=retry_failed)


# ==============================================================================
# Running a pack command
# ==============================================================================
def run_pack_command(cmd, args):
    fname = COMMAND_OWNER[cmd]
    pack = PACKS[fname]
    granted = set(load_permissions().get(fname, []))
    effective = sorted(set(pack["meta"]["permissions"]) & granted)

    job = {
        "mode": "cmd", "pack": pack["path"], "cmd": cmd, "args": list(args),
        "env": dict(ENV), "cwd": os.getcwd() if os.path.isdir(os.getcwd()) else user_home(effective_user()),
        "temp": user_tmp(effective_user()),
        "names": all_command_names(),
        "policy": build_policy(effective, f"run 'bin allow {_stem(fname)}'"),
    }
    flog("INFO", "bs.exec", f"running '{cmd}' from {fname} [grants: {', '.join(effective) or 'none'}]")
    t0 = time.monotonic()
    rc, output = run_worker(job, stream=True)
    ms = (time.monotonic() - t0) * 1000

    text = _ANSI_RE.sub("", output).replace("\r\n", "\n").rstrip("\n")
    if len(output) >= EXEC_LOG_LIMIT:
        text += "\n... (output truncated in log)"

    if rc == 126:
        flog("DENY", "bs.jail", f"'{cmd}' from {fname} was terminated by the jail")
        flog("DENY", "bs.exec", f"{fname}: \n{text}" if text else f"{fname}: (no output)")
    elif rc == 0:
        flog("OK", "bs.exec", f"{fname}: \n{text}" if text else f"{fname}: (no output)")
    else:
        flog("FAIL", "bs.exec", f"{fname}: exit status {rc}\n{text}")
    flog("INFO", "bs.exec", f"'{cmd}' finished in {ms:.0f} ms (status {rc})")


def dispatch(cmd, args):
    if cmd in BUILTINS:
        BUILTINS[cmd](args)
    elif cmd in COMMAND_OWNER:
        run_pack_command(cmd, args)
    else:
        print(f"{cmd}: command not found")
        flog("WARN", "shell", f"{cmd}: command not found")


# ==============================================================================
# Shell helpers and builtins
# ==============================================================================
def split_line(line):
    # POSIX mode would swallow the backslashes of Windows paths.
    posix = os.name != "nt"
    parts = shlex.split(line, posix=posix)
    if not posix:
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def builtin(*names):
    def deco(fn):
        for n in names:
            BUILTINS[n] = fn
        return fn
    return deco


@builtin("cd")
def b_cd(args):
    if not args:
        print(os.getcwd())
        return

    raw_target = " ".join(args).strip()

    home = os.environ.get("HOME") or user_home(SESSION["user"])

    if raw_target == "~":
        target = home

    elif raw_target.startswith("~/") or raw_target.startswith("~\\"):
        target = os.path.join(home, raw_target[2:])

    elif raw_target in ("/", "\\"):
        target = ROOT_DIR

    elif raw_target.startswith("/") or raw_target.startswith("\\"):
        target = os.path.join(ROOT_DIR, raw_target.lstrip("/\\"))

    else:
        target = os.path.abspath(raw_target)

    target = os.path.abspath(target)

    if not kernel_can_read(target):
        print(f"cd: {raw_target}: Permission denied")
        flog("DENY", "auth", f"{SESSION['user']}: cd {raw_target} refused")
        return

    try:
        os.chdir(target)
    except FileNotFoundError:
        print(f"cd: {raw_target}: No such file or directory")
    except NotADirectoryError:
        print(f"cd: {raw_target}: Not a directory")
    except PermissionError:
        print(f"cd: {raw_target}: Permission denied")
    except OSError as e:
        print(f"cd: {raw_target}: {e.strerror or e}")

@builtin("pwd")
def b_pwd(args):
    print(os.getcwd())


_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@builtin("export")
def b_export(args):
    if not args:
        for key in sorted(ENV):
            print(f"{key}={ENV[key]}")
        return
    for item in args:
        if "=" not in item:
            print(f"export: '{item}': expected VAR=value")
            continue
        key, value = item.split("=", 1)
        if not _NAME_RE.match(key):
            print(f"export: '{key}': not a valid identifier")
            continue
        os.environ[key] = value
        ENV[key] = value


@builtin("read")
def b_read(args):
    prompt, names, i = "", [], 0
    while i < len(args):
        if args[i] == "-p" and i + 1 < len(args):
            prompt, i = args[i + 1], i + 2
        else:
            names.append(args[i])
            i += 1
    names = names or ["REPLY"]
    try:
        line = input(prompt)
    except (KeyboardInterrupt, EOFError):
        print()
        return
    values = line.split(None, len(names) - 1)
    for idx, name in enumerate(names):
        value = values[idx] if idx < len(values) else ""
        ENV[name] = value
        os.environ[name] = value


@builtin("exit")
def b_exit(args):
    global run
    if args:
        try:
            int(args[0])
        except ValueError:
            print(f"exit: {args[0]}: numeric argument required")
            return
    print("exit")
    if SESSION["stack"]:
        left = SESSION["user"]
        pop_session()
        flog("INFO", "auth", f"{left} left, back to {SESSION['user']}")
        return
    run = False



# ------------------------------ users: whoami, id, passwd, su, sudo ------------------
@builtin("whoami")
def b_whoami(args):
    print(effective_user())


@builtin("id")
def b_id(args):
    users = load_users()
    name = effective_user()
    rec = users[name]
    print(f"uid={rec['uid']}({name}) sudo={'yes' if rec.get('sudo') else 'no'} "
          f"home={user_home(name, users)}")


@builtin("passwd")
def b_passwd(args):
    delete = "-d" in args
    names = [a for a in args if not a.startswith("-")]
    users = load_users()
    caller = effective_user()
    target = names[0] if names else caller
    if target not in users:
        print(f"passwd: user '{target}' does not exist")
        return
    caller_root = is_root_user(caller, users)
    if target != caller and not caller_root:
        print("passwd: you may only change your own password")
        flog("DENY", "auth", f"{SESSION['user']}: passwd {target} refused")
        return
    if delete:
        if not caller_root:
            print("passwd: only root can lock an account")
            return

        if target == "root":
            print("passwd: root password cannot be removed")
            return

        users[target]["hash"] = None
        users[target]["locked"] = True
        save_users(users)

        SUDO_CACHE.pop(target, None)

        print(f"passwd: account '{target}' locked")
        flog("INFO", "auth", f"account '{target}' locked by {SESSION['user']}")
        return
    if not caller_root and users[target].get("hash") is not None:
        if not check_password(target, "Current password: "):
            print("passwd: authentication failure")
            return
    pw = ask_new_password()
    if pw is None:
        print("passwd: password unchanged")
        return
    users[target]["hash"] = hash_password(pw)
    users[target]["locked"] = False
    save_users(users)
    SUDO_CACHE.pop(target, None)
    print("passwd: password updated successfully")
    flog("INFO", "auth", f"password of '{target}' changed by {SESSION['user']}")


@builtin("su")
def b_su(args):
    names = [a for a in args if not a.startswith("-")]
    target = names[0] if names else "root"
    users = load_users()
    if target not in users:
        print(f"su: user {target} does not exist")
        return
    if not is_root_user(effective_user(), users):
        if not check_password(target, "Password: "):
            print("su: Authentication failure")
            flog("DENY", "auth", f"{SESSION['user']}: su {target} failed")
            return
    flog("INFO", "auth", f"{SESSION['user']} -> su {target}")
    push_session(target)


@builtin("sudo")
def b_sudo(args):
    rest = list(args)
    target = "root"
    real = SESSION["user"]
    while rest and rest[0].startswith("-"):
        opt = rest.pop(0)
        if opt == "-k":
            SUDO_CACHE.pop(real, None)
            print("sudo: cached credentials forgotten")
        elif opt == "-u" and rest:
            target = rest.pop(0)
        else:
            print("usage: sudo [-k] [-u user] <command> [args...]")
            return
    if not rest:
        if not args:
            print("usage: sudo [-k] [-u user] <command> [args...]")
        return

    users = load_users()
    if target not in users:
        print(f"sudo: unknown user '{target}'")
        return

    if not is_root_user(effective_user(), users):
        rec = users.get(real, {})
        if not rec.get("sudo"):
            print(f"sudo: {real} is not in the sudoers list. This incident has been logged.")
            flog("DENY", "auth", f"{real}: sudo refused (not a sudoer): {' '.join(rest)}")
            return
        if SUDO_CACHE.get(real, 0) < time.monotonic():
            if rec.get("hash") is None:
                print("sudo: set a password first with 'passwd'")
                return
            if not check_password(real, f"[sudo] password for {real}: "):
                print("sudo: authentication failure")
                flog("DENY", "auth", f"{real}: sudo authentication failed")
                return
            SUDO_CACHE[real] = time.monotonic() + SUDO_TTL

    flog("INFO", "auth", f"{real} : sudo as {target} : {' '.join(rest)}")
    previous, depth = SESSION["effective"], len(SESSION["stack"])
    SESSION["effective"] = target
    try:
        dispatch(rest[0].lower(), rest[1:])
    finally:
        if len(SESSION["stack"]) == depth:  # 'sudo su' opens a new session, keep it
            SESSION["effective"] = previous


@builtin("adduser")
def b_adduser(args):
    if not require_root("adduser"):
        return
    sudo = "--sudo" in args
    names = [a for a in args if not a.startswith("-")]
    if len(names) != 1:
        print("usage: adduser [--sudo] <name>")
        return
    name = names[0].lower()
    problem = name_problem(name, load_users())
    if problem:
        print(f"adduser: {problem}")
        return
    pw = ask_new_password()
    if pw is None:
        print("adduser: cancelled")
        return
    create_user(name, pw, sudo=sudo)
    print(f"adduser: user '{name}' created, home {user_home(name)}")


@builtin("deluser")
def b_deluser(args):
    if not require_root("deluser"):
        return
    remove_home = "--remove-home" in args
    names = [a for a in args if not a.startswith("-")]
    if len(names) != 1:
        print("usage: deluser [--remove-home] <name>")
        return
    name = names[0]
    users = load_users()
    active = {SESSION["user"], SESSION["effective"]} | {f["user"] for f in SESSION["stack"]}
    if name not in users:
        print(f"deluser: user '{name}' does not exist")
    elif name == "root":
        print("deluser: root cannot be removed")
    elif name in active:
        print(f"deluser: '{name}' is logged in")
    else:
        home = user_home(name, users)
        del users[name]
        save_users(users)
        SUDO_CACHE.pop(name, None)
        if remove_home:
            for path, base in ((home, HOME_DIR), (user_tmp(name), TMP_DIR)):
                if os.path.dirname(os.path.realpath(path)) == os.path.realpath(base):
                    shutil.rmtree(path, ignore_errors=True)
        flog("INFO", "auth", f"account '{name}' removed by {SESSION['user']} (home removed: {remove_home})")
        print(f"deluser: user '{name}' removed" + ("" if remove_home else f" (home kept at {home})"))


@builtin("sudoers")
def b_sudoers(args):
    if not require_root("sudoers"):
        return
    users = load_users()
    action = args[0] if args else "list"
    if action == "list":
        for n, rec in sorted(users.items()):
            if rec.get("sudo"):
                print(n)
    elif action in ("add", "rm") and len(args) == 2:
        name = args[1]
        if name not in users or name == "root":
            print(f"sudoers: cannot change '{name}'")
            return
        users[name]["sudo"] = action == "add"
        save_users(users)
        flog("INFO", "auth", f"sudo for '{name}': {action} by {SESSION['user']}")
        print(f"sudoers: '{name}' {'may now' if action == 'add' else 'may no longer'} use sudo")
    else:
        print("usage: sudoers [list | add <user> | rm <user>]")


# ------------------------------ script engine (.kl) ----------------------------
_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_VAR_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_TRUE = ("true", "1", "yes", "on")
_FALSE = ("false", "0", "no", "off", "")


def _number(text):
    try:
        return float(text)
    except ValueError:
        return None


def eval_condition(raw):
    cond = raw.strip()
    if cond.lower() in _TRUE:
        return True
    if cond.lower() in _FALSE:
        return False
    # whole variable names only; unknown variables become empty, like a shell
    cond = _VAR_RE.sub(lambda m: str(ENV.get(m.group(1) or m.group(2), "")), cond)
    low = cond.strip().lower()
    if low in _TRUE:
        return True
    if low in _FALSE:
        return False
    for op in ("==", "!=", ">=", "<=", ">", "<"):
        if op in cond:
            left, right = (s.strip().strip("\"'") for s in cond.split(op, 1))
            ln, rn = _number(left), _number(right)
            if ln is not None and rn is not None:
                left, right = ln, rn
            try:
                return {"==": left == right, "!=": left != right, ">": left > right,
                        "<": left < right, ">=": left >= right, "<=": left <= right}[op]
            except TypeError:
                return False
    return False


def _strip_colon(text):
    text = text.strip()
    return text[:-1].rstrip() if text.endswith(":") else text


def _collect_block(lines, i):
    body = []
    while i < len(lines):
        raw = lines[i].rstrip("\r\n")
        if not raw.strip():
            i += 1
            continue
        if raw.startswith("    "):
            body.append(raw[4:])
        elif raw.startswith("\t"):
            body.append(raw[1:])
        else:
            break
        i += 1
    return body, i


def execute_lines(lines):
    """Run script lines. Returns 'break', 'continue' or None."""
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("#"):
            i += 1
            continue
        if s in ("break", "continue"):
            return s
        if s.startswith("elif ") or s in ("else", "else:"):
            print(f"script: syntax error near '{s.split()[0].rstrip(':')}' without a matching if")
            i += 1
            continue

        if s.startswith("if "):
            cond = _strip_colon(s[3:])
            body, i = _collect_block(lines, i + 1)
            elifs, else_block = [], None
            while i < len(lines):
                nxt = lines[i].strip()
                if not nxt or nxt.startswith("#"):
                    i += 1
                elif nxt.startswith("elif "):
                    e_body, i = _collect_block(lines, i + 1)
                    elifs.append((_strip_colon(nxt[5:]), e_body))
                elif nxt in ("else:", "else"):
                    else_block, i = _collect_block(lines, i + 1)
                else:
                    break
            chosen = None
            if eval_condition(cond):
                chosen = body
            else:
                for e_cond, e_body in elifs:
                    if eval_condition(e_cond):
                        chosen = e_body
                        break
                else:
                    chosen = else_block
            if chosen:
                sig = execute_lines(chosen)
                if sig:
                    return sig
            continue

        if s.startswith("while "):
            cond = _strip_colon(s[6:])
            body, i = _collect_block(lines, i + 1)
            count = 0
            while eval_condition(cond):
                if count >= MAX_LOOPS:
                    print(f"script: loop limit ({MAX_LOOPS}) reached, stopping")
                    break
                if execute_lines(body) == "break":
                    break
                count += 1
            continue

        if _ASSIGN_RE.match(s):
            key, value = s.split("=", 1)
            try:
                value = " ".join(split_line(value))
            except ValueError:
                value = value.strip()
            ENV[key.strip()] = value
            os.environ[key.strip()] = value
            i += 1
            continue

        try:
            parts = split_line(s)
        except ValueError as e:
            print(f"script: syntax error: {e}")
            i += 1
            continue
        if parts:
            dispatch(parts[0].lower(), parts[1:])
        i += 1
    return None


@builtin("if", "while")
def b_flow(args):
    print("if/while: only valid inside .kl scripts (run <file>.kl)")


# ------------------------------------ run -------------------------------------
def _shebang_kind(filename):
    try:
        with open(filename, "r", encoding="utf-8", errors="ignore") as f:
            for _ in range(5):
                line = f.readline()
                if not line:
                    break
                s = line.strip()
                if s.startswith("#!"):
                    sb = s[2:].strip().lower()
                    if "bash" in sb or sb in ("/bin/sh", "sh"):
                        return "shell"
                    if "bin/run" in sb or sb.endswith("/run"):
                        return "kl"
                    if "python" in sb:
                        return "python"
    except OSError:
        pass
    return None


def _confirm(question):
    try:
        return input(f"{question} [y/N] ").strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        print()
        return False


@builtin("run", "bash", "./")
def b_run(args):
    rest = list(args)
    flags = set()
    while rest and rest[0] in ("--net", "--exec", "--native"):
        flags.add(rest.pop(0)[2:])
    if not rest:
        print("usage: run [--net] [--exec] [--native] <file> [args...]")
        print("  .py runs confined to the jail; the flags grant that run extra permissions")
        print("  .kl runs in the shell; .sh .bat .exe .com run natively (outside the jail)")
        return

    filename, extra = rest[0], rest[1:]
    if not os.path.exists(filename):
        print(f"run: {filename}: No such file or directory")
        return
    if os.path.isdir(filename):
        print(f"run: {filename}: Is a directory")
        return
    if not kernel_can_read(os.path.abspath(filename)):
        print(f"run: {filename}: Permission denied")
        flog("DENY", "auth", f"{SESSION['user']}: run {filename} refused")
        return
    if flags & {"exec", "native"} and not is_root_user(effective_user()):
        print("run: --exec and --native are restricted to root (try 'sudo run ...')")
        return

    ext = os.path.splitext(filename)[1].lower()
    kind = _shebang_kind(filename)
    try:
        if kind == "kl" or ext == ".kl":
            with open(filename, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            sig = execute_lines(lines)
            if sig:
                print(f"run: '{sig}' used outside of a loop")
            return

        if kind == "python" or ext == ".py":
            job = {
                "mode": "script", "script": os.path.abspath(filename), "args": extra,
                "env": dict(ENV), "cwd": os.getcwd(), "temp": user_tmp(effective_user()),
                "policy": build_policy(sorted(flags), "re-run with --net / --exec / --native"),
            }
            flog("INFO", "bs.exec", f"run {filename} [grants: {', '.join(sorted(flags)) or 'none'}]")
            rc, output = run_worker(job, stream=True)
            text = _ANSI_RE.sub("", output).rstrip("\n")
            flog("DENY" if rc == 126 else "INFO", "bs.exec", f"{filename}: status {rc}\n{text}")
            if rc not in (0, 126):
                print(f"run: {filename}: exited with status {rc}")
            return

        native = None
        if kind == "shell" or ext == ".sh":
            native = ["bash", filename] if SYSTEM in ("Linux", "Darwin") else None
            if native is None:
                print("run: shell scripts are not supported on this operating system")
                return
        elif ext in (".exe", ".com") and SYSTEM == "Windows":
            native = [filename]
        elif ext in (".bat", ".cmd") and SYSTEM == "Windows":
            native = ["cmd", "/c", filename]
        else:
            print(f"run: {filename}: unsupported or unrecognized file type")
            return

        if not is_root_user(effective_user()):
            print("run: native programs run outside the jail; only root may start them (try 'sudo run ...')")
            return
        if "exec" not in flags and not _confirm(
                f"run: '{filename}' is a native program and runs OUTSIDE the jail. Continue?"):
            print("run: cancelled")
            return
        flog("INFO", "bs.exec", f"native run: {' '.join(native)}")
        proc = subprocess.run(native + extra)
        if proc.returncode != 0:
            print(f"run: {filename}: exited with status {proc.returncode}")

    except FileNotFoundError as e:
        print(f"run: {e.filename or filename}: command not found")
    except OSError as e:
        print(f"run: {filename}: {e.strerror or e}")


# ==============================================================================
# Mirrors (package list only, no per-file checksums)
# ==============================================================================
_PACK_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.py$")
_WIN_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


def valid_pack_name(name):
    """A package name must be a plain file name: no directories, drives, streams or device names."""
    if not isinstance(name, str) or not _PACK_NAME_RE.match(name) or ".." in name:
        return False
    return name.split(".")[0].lower() not in _WIN_RESERVED


def _clean_pack_map(mapping, source):
    clean = {}
    for fname, url in mapping.items():
        if valid_pack_name(fname) and isinstance(url, str) and url.lower().startswith(("https://", "http://")):
            clean[fname] = url
        else:
            klog("WARN", "bs.mirror", f"{source}: ignoring unsafe package entry {str(fname)[:60]!r}")
    return clean


def load_cached_packlist():
    cached = _load_json(PACKLIST_PATH, {})
    AVAILABLE_PACKS.clear()
    if isinstance(cached, dict) and cached:
        AVAILABLE_PACKS.update(_clean_pack_map(cached, "cache"))
    return len(AVAILABLE_PACKS)


def _to_raw(url):
    if "github.com" in url and "/blob/" in url:
        return url.replace("github.com", "raw.githubusercontent.com").replace("/blob/", "/")
    return url


def load_mirrors():
    """Read mirror.txt and merge package lists. Earlier mirrors win on conflicts."""
    AVAILABLE_PACKS.clear()
    urls = []
    if os.path.exists(MIRROR_LIST_PATH):
        try:
            with open(MIRROR_LIST_PATH, "r", encoding="utf-8") as f:
                urls = [l.strip() for l in f if l.strip() and not l.startswith("#")]
            klog("INFO", "bs.mirror", f"mirror.txt: {len(urls)} source(s) configured")
        except OSError as e:
            klog("FAIL", "bs.mirror", f"mirror.txt: cannot read: {e}")

    if not urls:
        urls = [OFFICIAL_MIRROR_URL]
        try:
            os.makedirs(MIRROR_DIR, exist_ok=True)
            with open(MIRROR_LIST_PATH, "w", encoding="utf-8") as f:
                f.write(OFFICIAL_MIRROR_URL + "\n")
            klog("WARN", "bs.mirror", "mirror.txt is empty, restored official mirror")
        except OSError as e:
            klog("FAIL", "bs.mirror", f"mirror.txt: cannot write: {e}")

    reached = False
    for m_url in urls:
        try:
            fetch_url = _to_raw(m_url)
            resp = requests.get(fetch_url, timeout=6)
            resp.raise_for_status()
            mirror = json.loads(resp.text)
            name = mirror.get("name", "Unknown Mirror")
            pack_base = mirror.get("pack-url")
            ver_url = mirror.get("kernel", {}).get(ver)
            klog("OK", "bs.mirror", f"connected to '{name}'")
            reached = True

            if not ver_url:
                klog("WARN", "bs.mirror", f"'{name}': kernel {ver} is not supported by this mirror")
                continue
            r = requests.get(_to_raw(ver_url), timeout=6)
            r.raise_for_status()
            pack_list = json.loads(r.text).get("pack", [])
            klog("OK", "bs.mirror", f"'{name}': kernel {ver} manifest loaded ({len(pack_list)} packages)")

            if not pack_base:
                pack_base = fetch_url.rsplit("/", 1)[0] + "/bin/"
            if not pack_base.endswith("/"):
                pack_base += "/"
            if not pack_base.lower().startswith(("https://", "http://")):
                klog("WARN", "bs.mirror", f"'{name}': pack-url is not an http(s) URL, ignored")
                continue
            entries = {}
            for item in pack_list:
                fname = item if str(item).endswith(".py") else f"{item}.py"
                entries[fname] = pack_base + fname
            for fname, url in _clean_pack_map(entries, name).items():
                AVAILABLE_PACKS.setdefault(fname, url)
        except Exception as e:
            klog("FAIL", "bs.mirror", f"{m_url}: unreachable ({e})")

    if AVAILABLE_PACKS:
        try:
            _save_json(PACKLIST_PATH, AVAILABLE_PACKS)
        except OSError:
            pass
    elif not reached:
        count = load_cached_packlist()
        if count:
            klog("WARN", "bs.mirror", f"no mirror reachable, using cached package list ({count} entries)")
        else:
            klog("WARN", "bs.mirror", "no mirror reachable and no cached package list")


# ==============================================================================
# Package manager: the `bin` builtin
# ==============================================================================
def _resolve_installed(name):
    name = os.path.basename(name)
    files = [f for f in PACKS]
    for cand in (name, name + ".py"):
        if cand in PACKS:
            return cand
    matches = [f for f in files if _stem(f) == name]
    return sorted(matches)[-1] if matches else None


def _resolve_available(name):
    name = os.path.basename(name)
    for cand in (name, name + ".py"):
        if cand in AVAILABLE_PACKS:
            return cand
    matches = [f for f in AVAILABLE_PACKS if _stem(f) == name]
    return sorted(matches)[-1] if matches else None


def _describe_perms(perms):
    for p in perms:
        print(f"    {p:<9}{KNOWN_PERMS[p]}")


def _grant(fname, perms):
    store = load_permissions()
    store[fname] = sorted(set(perms))
    save_permissions(store)


def bin_install(rest):
    fname = _resolve_available(rest[0])
    if not fname:
        klog("FAIL", "bs.pm", f"{rest[0]}: not found in package index (try 'bin list' or 'bin update')")
        return
    if not valid_pack_name(fname):  # second check, right before the name is used in a path
        klog("DENY", "bs.pm", f"{fname!r}: unsafe package name, installation refused")
        return
    os.makedirs(BIN_DIR, exist_ok=True)
    os.makedirs(TMP_DIR, exist_ok=True)
    target = os.path.join(BIN_DIR, fname)
    tmp = os.path.join(TMP_DIR, fname + ".download")
    for path, base in ((target, BIN_DIR), (tmp, TMP_DIR)):
        if os.path.dirname(os.path.realpath(path)) != os.path.realpath(base):
            klog("DENY", "bs.pm", f"{fname}: resolves outside {base}, installation refused")
            return
    klog("INFO", "bs.pm", f"{'upgrading' if os.path.exists(target) else 'installing'} {fname}")
    try:
        resp = requests.get(AVAILABLE_PACKS[fname], timeout=10)
        resp.raise_for_status()
        with open(tmp, "wb") as f:
            f.write(resp.content)

        meta, err = read_pack_meta(tmp)
        if err:
            klog("FAIL", "bs.pm", f"{fname}: download is not a valid Python package ({err}), aborted")
            return

        notes = static_notes(tmp)
        if notes:
            klog("INFO", "bs.pm", f"{fname}: static scan: {', '.join(notes)}")

        grant = []
        if meta["permissions"]:
            print(f"bs.pm: {fname} requests these permissions:")
            _describe_perms(meta["permissions"])
            if _confirm("bs.pm: grant them?"):
                grant = meta["permissions"]
            else:
                klog("WARN", "bs.pm", f"{fname}: installing without them, those features will be blocked")

        for other in list(PACKS):  # remove other versions of the same package
            if other != fname and _stem(other) == _stem(fname):
                try:
                    os.remove(os.path.join(BIN_DIR, other))
                    klog("INFO", "bs.pm", f"{other}: removed (replaced by {fname})")
                except OSError:
                    pass
        os.replace(tmp, target)
        _grant(fname, grant)
        klog("OK", "bs.pm", f"{fname}: installed")
        reload_bin(sync=False)
    except Exception as e:
        klog("FAIL", "bs.pm", f"{fname}: installation failed: {e}")
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def bin_allow(rest):
    yes = "-y" in rest
    names = [r for r in rest if not r.startswith("-")]
    if "-a" in rest or "--all" in rest:
        targets = [f for f in sorted(PACKS) if PACKS[f]["meta"]["permissions"]]
    elif names:
        fname = _resolve_installed(names[0])
        if not fname:
            klog("FAIL", "bs.pm", f"{names[0]}: package is not installed")
            return
        targets = [fname]
    else:
        print("usage: bin allow <pkg> [-y]   |   bin allow -a [-y]")
        return

    targets = [f for f in targets if PACKS[f]["meta"]["permissions"]]
    if not targets:
        print("bs.pm: nothing to grant, no package requests permissions")
        return
    for f in targets:
        print(f"bs.pm: {f} requests:")
        _describe_perms(PACKS[f]["meta"]["permissions"])
    if not yes and not _confirm("bs.pm: grant all of the above?"):
        print("bs.pm: cancelled")
        return
    for f in targets:
        _grant(f, PACKS[f]["meta"]["permissions"])
        klog("OK", "bs.pm", f"{f}: granted {', '.join(PACKS[f]['meta']['permissions'])}")


_BIN_ROOT_ONLY = {"install", "add", "uninstall", "remove", "del", "allow", "deny", "revoke",
                  "update", "refresh", "log"}


def bin_command(args):
    sub = args[0] if args else ""
    rest = args[1:]
    if (sub in _BIN_ROOT_ONLY or (sub == "jail" and rest and rest[0] in ("add", "rm"))) \
            and not require_root(f"bin {sub}"):
        return

    if sub == "reload":
        klog("INFO", "bs.pm", "reloading packages from local storage (retrying failed ones)")
        reload_bin(sync=False, retry_failed=True)

    elif sub in ("update", "refresh"):
        klog("INFO", "bs.pm", "synchronizing package index from mirrors")
        reload_bin(sync=True)
        klog("OK", "bs.pm", f"package index updated ({len(AVAILABLE_PACKS)} packages available)")

    elif sub in ("list", "search"):
        if not AVAILABLE_PACKS:
            klog("WARN", "bs.pm", "package index is empty, run 'bin update'")
            return
        installed = set(PACKS)
        keyword = rest[0].lower() if rest else ""
        print(f"{'PACKAGE':<28}STATUS")
        for pkg in sorted(AVAILABLE_PACKS):
            if keyword and keyword not in pkg.lower():
                continue
            print(f"{pkg:<28}{'installed' if pkg in installed else 'available'}")

    elif sub in ("installed", "listbin", "perms"):
        if not PACKS:
            klog("INFO", "bs.pm", "no packages installed")
            return
        granted_all = load_permissions()
        print(f"{'PACKAGE':<28}{'AUTHOR':<16}{'REQUESTS':<22}GRANTED")
        for f in sorted(PACKS):
            asked = PACKS[f]["meta"]["permissions"]
            got = [p for p in asked if p in granted_all.get(f, [])]
            print(f"{f:<28}{PACKS[f]['meta']['author']:<16}{','.join(asked) or '-':<22}{','.join(got) or '-'}")

    elif sub == "info" and rest:
        fname = _resolve_installed(rest[0])
        if not fname:
            klog("FAIL", "bs.pm", f"{rest[0]}: package is not installed")
            return
        pack = PACKS[fname]
        meta = pack["meta"]
        granted = load_permissions().get(fname, [])
        print(f"Package    : {fname}")
        print(f"Author     : {meta['author']}")
        print(f"Version    : {meta['version']}")
        print(f"Description: {meta['description']}")
        print(f"Commands   : {', '.join(pack['commands']) or 'n/a'}")
        print(f"Requests   : {', '.join(meta['permissions']) or 'none'}")
        print(f"Granted    : {', '.join(p for p in meta['permissions'] if p in granted) or 'none'}")
        print(f"Static scan: {', '.join(static_notes(pack['path'])) or 'nothing notable'}")
        if pack["error"]:
            print(f"Error      : {pack['error']}")

    elif sub in ("install", "add") and rest:
        bin_install(rest)

    elif sub in ("uninstall", "remove", "del") and rest:
        fname = _resolve_installed(rest[0])
        if not fname:
            klog("FAIL", "bs.pm", f"{rest[0]}: package is not installed")
            return
        try:
            os.remove(PACKS[fname]["path"])
            store = load_permissions()
            if store.pop(fname, None) is not None:
                save_permissions(store)
            klog("OK", "bs.pm", f"{fname}: removed")
            reload_bin(sync=False)
        except OSError as e:
            klog("FAIL", "bs.pm", f"{fname}: cannot remove: {e}")

    elif sub == "allow":
        bin_allow(rest)

    elif sub in ("deny", "revoke") and rest:
        fname = _resolve_installed(rest[0])
        if not fname:
            klog("FAIL", "bs.pm", f"{rest[0]}: package is not installed")
            return
        store = load_permissions()
        store.pop(fname, None)
        save_permissions(store)
        klog("OK", "bs.pm", f"{fname}: all granted permissions revoked")

    elif sub == "jail":
        conf = load_jail_conf()
        action = rest[0] if rest else ""
        if action in ("add", "rm") and len(rest) > 1:
            path = os.path.abspath(" ".join(rest[1:]))
            if action == "add" and path not in conf["writable"]:
                conf["writable"].append(path)
            elif action == "rm" and path in conf["writable"]:
                conf["writable"].remove(path)
            _save_json(JAIL_CONF_PATH, conf)
            klog("OK", "bs.jail", f"writable directories updated ({action}: {path})")
        else:
            print(f"root's home   : {ROOT_HOME}")
            print(f"Home / temp   : per user (home/<user>, tmp/<user>), root may write the whole tree")
            print(f"Extra writable: {', '.join(conf['writable']) or 'none'} (root only)")
            print(f"Limits        : time {conf['timeout_seconds'] or 'off'}s, memory {conf['memory_mb'] or 'off'} MB, "
                  f"output {conf['output_mb'] or 'off'} MB")
            print(f"Read outside  : {'allowed' if conf['read_anywhere'] else 'denied'}")
            print("Edit etc/jail.json to change 'read_anywhere', 'read_extra' and the limits (0 = off).")
            print("usage: bin jail [add <dir> | rm <dir>]")

    elif sub == "log":
        try:
            with open(LAST_LOG_PATH, "r", encoding="utf-8") as f:
                print(f.read())
        except OSError as e:
            klog("FAIL", "bs.pm", f"cannot read {LAST_LOG_PATH}: {e}")

    else:
        print("""Usage: bin <command> [package]

  list [keyword]        list packages in the mirror index
  installed | perms     list installed packages with requested/granted permissions
  info <pkg>            show metadata, commands, permissions and a static scan
  install <pkg>         download and install a package (asks about permissions)
  uninstall <pkg>       remove a package
  allow <pkg> [-y]      grant the permissions a package requests (-a: all packages)
  deny <pkg>            revoke all permissions of a package
  jail [add|rm <dir>]   show the jail policy, or manage extra writable directories
  update                synchronize the package index from mirrors
  reload                rescan usr/bin (no network)
  log                   show the last boot log""")


BUILTINS["bin"] = bin_command

# ==============================================================================
# Other
# ==============================================================================

# ==============================================================================
# Shell
# ==============================================================================
def main():
    global run
    for d in (ROOT_HOME, HOME_DIR, TMP_DIR):
        os.makedirs(d, exist_ok=True)
    load_bin_commands(sync=False)  # offline-first: the mirror is only contacted by 'bin update'
    time.sleep(1)
    #env.clear()

    if not first_boot_setup():
        login()
    print(rf"""
Welcome to klpython {ver} by longtrinh2666 on github.
                     ┌──────────────────────────┐
                     │      __                  │
                     │     |  \                 │
                     │      \$$\                │
                     │       \$$\               │
                     │        >$$\              │
                     │       /  $$              │
                     │      /  $$               │ 
                     │     |  $$     _________  │
                     │      \$$     |         \ │
                     │              \$$$$$$$$$$ │
                     └──────────────────────────┘
""")
    while run:
        cwd = os.getcwd()
        os.environ["PWD"] = cwd
        PWD = cwd

        users = load_users()
        user = SESSION["user"]
        sign = "#" if is_root_user(user, users) else "$"
        HOME = user_home(user, users)

        norm_cwd = os.path.normcase(os.path.realpath(cwd))
        norm_home = os.path.normcase(os.path.realpath(HOME))
        norm_root = os.path.normcase(os.path.realpath(ROOT_DIR))

        try:
            if norm_cwd == norm_root:
                disp_pwd = "/"
            elif norm_cwd == norm_home:
                disp_pwd = "~"
            elif os.path.commonpath((norm_cwd, norm_home)) == norm_home:
                rel = os.path.relpath(cwd, HOME).replace("\\", "/")
                disp_pwd = f"~/{rel}"
            elif os.path.commonpath((norm_cwd, norm_root)) == norm_root:
                rel = os.path.relpath(cwd, ROOT_DIR).replace("\\", "/")
                disp_pwd = f"/{rel}"
            else:
                disp_pwd = cwd
        except ValueError:
            disp_pwd = cwd

        try:
            user_input = input(f"{user}@{platform.node()}: {disp_pwd}{sign} ").strip()
        except EOFError:
            if SESSION["stack"]:  # Ctrl+D leaves a 'su' session like 'exit' does
                print()
                pop_session()
                continue
            break
        except KeyboardInterrupt:
            break
        if not user_input:
            continue

        try:
            parts = split_line(user_input)
        except ValueError as e:
            print(f"shell: syntax error: {e}")
            continue
        if not parts:
            continue

        cmd, args = parts[0].lower(), parts[1:]
        flog("INFO", "shell", f"{user}: {cwd}{sign} {user_input}")  # silent: log file only
        if cmd.startswith("#"):
            continue
        try:
            dispatch(cmd, args)
        except KeyboardInterrupt:
            print()
        except Exception as e:
            klog("FAIL", f"cmd.{cmd}", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()