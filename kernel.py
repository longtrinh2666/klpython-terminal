# ==============================================================================
# KLPYTHON TERMINAL KERNEL 1.3.0
# Multi-mirror pack loader (BS - Bin Service) + shell loop
# ==============================================================================
import ast
import atexit
import builtins
import hashlib
import importlib
import importlib.util
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime

# ------------------------------------------------------------------------------
# Paths / ENV (ROOT_DIR chỉ định nghĩa MỘT lần, theo vị trí file kernel)
# ------------------------------------------------------------------------------
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
BIN_DIR = os.path.join(ROOT_DIR, "usr", "bin")
TMP_DIR = os.path.join(ROOT_DIR, "tmp")
ETC_DIR = os.path.join(ROOT_DIR, "etc")
CACHE_DIR = os.path.join(ROOT_DIR, "var", "cache")
LOG_DIR = os.path.join(ROOT_DIR, "var", "log")
ver = "1.3.0"
run = True
username = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
ENV = {
    "ver": ver,
    "ROOT_DIR": ROOT_DIR,
    "BIN_DIR": BIN_DIR,
    "ETC_DIR": ETC_DIR,
    "CACHE_DIR": CACHE_DIR,
    "LOG_DIR": LOG_DIR,
    "username": username,
}
SYSTEM = platform.system()

# ------------------------------------------------------------------------------
# Dependencies: kiểm tra trước, chỉ pip install cái thiếu
# ------------------------------------------------------------------------------
def _needed_modules():
    # {tên module để import: tên gói pip (None = thư viện chuẩn, không cài được)}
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
    missing = {}
    for mod, pip_name in _needed_modules().items():
        if importlib.util.find_spec(mod) is None:
            missing[mod] = pip_name

    if not missing:
        return

    unfixable = [m for m, p in missing.items() if p is None]
    if unfixable:
        print("E: thiếu module hệ thống (không cài được bằng pip):", ", ".join(unfixable))
        sys.exit(1)

    pkgs = sorted(set(missing.values()))
    print("Thiếu các module Python:", ", ".join(pkgs))
    while True:
        ans = input("Cài đặt ngay? (y/n): ").strip().lower()
        if ans == "n":
            sys.exit(1)
        if ans == "y":
            break
        print("Chỉ nhập y hoặc n")

    try:
        subprocess.run([sys.executable, "-m", "pip", "install", *pkgs], check=True)
        importlib.invalidate_caches()
    except Exception as e:
        print("E: cài đặt thất bại:", e)
        sys.exit(1)


ensure_dependencies()

import requests  # noqa: E402

try:
    import readline  # Linux / macOS
except ImportError:
    import pyreadline3 as readline  # Windows

# History
if SYSTEM == "Windows":
    histfile = os.path.join(os.environ.get("TEMP", ROOT_DIR), "myshell_history.txt")
else:
    histfile = os.path.join("/tmp", "myshell_history.txt")
try:
    readline.read_history_file(histfile)
except Exception:
    pass
atexit.register(lambda: readline.write_history_file(histfile))

if os.path.isdir(os.path.join(ROOT_DIR, "root")):
    os.chdir(os.path.join(ROOT_DIR, "root"))

# ==============================================================================
# BS - Bin Service: config
# ==============================================================================
MIRROR_DIR = os.path.join(ETC_DIR, "mirror")
HASH_CACHE_PATH = os.path.join(CACHE_DIR, "hash_cache.json")
MIRROR_LIST_PATH = os.path.join(MIRROR_DIR, "mirror.txt")
TRUST_STORE_PATH = os.path.join(MIRROR_DIR, "trusted.json")
BS_LOG_DIR = os.path.join(LOG_DIR, "kernel", "BS")
LAST_LOG_PATH = os.path.join(BS_LOG_DIR, "last-logs.txt")
ARCHIVE_KEEP = 10

OFFICIAL_MIRROR_URL = (
    "https://raw.githubusercontent.com/longtrinh2666/klpython-terminal/"
    "refs/heads/mirror/mirror.json"
)

ONLINE = True
commands = {}
VALID_HASHES_BIN = {}      # {author: {file: sha256}}
AVAILABLE_PACKS = {}       # {file: download_url}
MIRROR_PACK_GROUPS = {}    # {mirror_name: [packs]}

BLACKLIST_MODULES = {
    "os", "sys", "subprocess", "socket", "shutil", "ctypes", "cffi",
    "pickle", "importlib", "multiprocessing", "threading", "requests", "urllib",
}
DANGEROUS_CALLS = {
    "eval", "exec", "compile", "open", "__import__", "getattr", "setattr",
    "delattr", "globals", "locals", "vars", "input",
}
DANGEROUS_ATTRS = {
    "__subclasses__", "__globals__", "__builtins__", "__class__", "__bases__",
    "__mro__", "__code__", "__closure__", "system", "popen",
}

# ==============================================================================
# Logger: console kiểu systemd, file kiểu dmesg
# ==============================================================================
if os.name == "nt":
    os.system("")  # bật ANSI trong cmd/PowerShell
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
    "SAND": (" SAND ", "35"),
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


def flog(level: str, unit: str, msg: str):
    """Chỉ ghi vào file log, không in ra màn hình."""
    elapsed = time.monotonic() - _BOOT_T0
    line = f"[{elapsed:12.6f}] [{level:<4}] [{unit}] {msg}\n"
    for f in _log_files:
        try:
            f.write(line)
            f.flush()
        except Exception:
            pass


def klog(level: str, unit: str, msg: str):
    """In ra màn hình và ghi vào file log."""
    inner, color = _LEVELS.get(level, ("  ??  ", "0"))
    tag = f"[\033[{color}m{inner}\033[0m]" if COLOR_ENABLED else f"[{inner}]"
    print(f"{tag} {unit}: {msg}")
    flog(level, unit, msg)
    
COMMAND_SOURCE = {}   # {tên lệnh: file pack đã đăng ký}
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
EXEC_LOG_LIMIT = 20000  # tối đa ký tự output chép vào log cho mỗi lệnh


class _Tee:
    """Vừa in ra màn hình thật, vừa giữ bản sao để ghi log."""
    def __init__(self, real):
        self._real = real
        self._buf = []
        self._size = 0

    def write(self, s):
        n = self._real.write(s)
        if self._size < EXEC_LOG_LIMIT:
            self._buf.append(s)
            self._size += len(s)
        return n

    def flush(self):
        self._real.flush()

    def getvalue(self):
        return "".join(self._buf)

    def __getattr__(self, name):   # isatty, fileno, encoding... cho curses/input
        return getattr(self._real, name)


def run_command(cmd: str, args: list):
    src = COMMAND_SOURCE.get(cmd, "unknown")
    flog("INFO", "bs.exec", f"running {cmd} command from {src}")

    real = sys.stdout
    tee = _Tee(real)
    sys.stdout = tee
    t0 = time.monotonic()
    err = None
    exit_exc = None
    try:
        commands[cmd](args)
    except SystemExit as e:
        exit_exc = e
    except KeyboardInterrupt:
        print()
        err = "interrupted"
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    finally:
        sys.stdout = real

    out = _ANSI_RE.sub("", tee.getvalue()).replace("\r\n", "\n").rstrip("\n")
    if tee._size >= EXEC_LOG_LIMIT:
        out += "\n... (output truncated in log)"

    if err:
        klog("FAIL", f"cmd.{cmd}", err)          # hiện ra màn hình + ghi log
        flog("FAIL", "bs.exec", f"{src}: {err}")
    else:
        flog("OK", "bs.exec", f"{src}: \n{out}" if out else f"{src}: (no output)")
    flog("INFO", "bs.exec", f"done ({(time.monotonic() - t0) * 1000:.0f} ms)")

    if exit_exc:
        raise exit_exc
    
def _call_register(fn, fname: str):
    before = dict(commands)
    try:
        fn(commands, ENV)
    except TypeError:
        fn(commands)
    for k, v in commands.items():
        if k not in before or before[k] is not v:
            COMMAND_SOURCE[k] = fname
# ==============================================================================
# Hash / cache / trust
# ==============================================================================
def get_normalized_sha256(file_path: str) -> str:
    """Chuẩn hóa CRLF/LF + khoảng trắng đầu cuối rồi mới băm SHA-256."""
    try:
        with open(file_path, "rb") as f:
            content = f.read().decode("utf-8", errors="ignore")
    except Exception:
        content = ""
    content = content.replace("\r\n", "\n").strip()
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _merge_hashes(data: dict, override: bool = False) -> int:
    count = 0
    for author, files in data.items():
        if not isinstance(files, dict):
            continue
        slot = VALID_HASHES_BIN.setdefault(author, {})
        for fname, h in files.items():
            if override or fname not in slot:
                slot[fname] = h
                count += 1
    return count


def save_hash_cache():
    """Chỉ lưu hash lấy từ mirror (chưa trộn trusted.json)."""
    try:
        os.makedirs(os.path.dirname(HASH_CACHE_PATH), exist_ok=True)
        with open(HASH_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(VALID_HASHES_BIN, f, indent=2)
        total = sum(len(v) for v in VALID_HASHES_BIN.values())
        klog("OK", "bs.cache", f"hash cache written ({total} entries)")
    except Exception as e:
        klog("FAIL", "bs.cache", f"cannot write hash cache: {e}")


def _load_json_hashes(path: str, override: bool) -> None:
    name = os.path.basename(path)
    if not os.path.exists(path):
        klog("INFO", "bs.cache", f"{name} not found, skipping")
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            count = _merge_hashes(json.load(f), override=override)
        klog("OK", "bs.cache", f"loaded {name} ({count} entries)")
    except Exception as e:
        klog("FAIL", "bs.cache", f"cannot read {name}: {e}")


def load_offline_hashes():
    _load_json_hashes(HASH_CACHE_PATH, override=False)


def load_trust_store():
    """trusted.json luôn được nạp (cả online lẫn offline), ghi đè mirror."""
    _load_json_hashes(TRUST_STORE_PATH, override=True)


def extract_bin_author(file_path: str) -> str:
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if s.startswith("author") or s.startswith("cfs_author"):
                    parts = s.split("=")
                    if len(parts) > 1:
                        return parts[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return "unknown"


def scan_malicious(file_path: str) -> list:
    """Quét AST. Trả về danh sách lý do; rỗng = sạch."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except SyntaxError as e:
        return [f"syntax error: {e}"]
    except Exception as e:
        return [f"unreadable: {e}"]

    reasons = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] in BLACKLIST_MODULES:
                    reasons.append(f"import {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in BLACKLIST_MODULES:
                reasons.append(f"from {node.module} import ...")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in DANGEROUS_CALLS:
                reasons.append(f"call {node.func.id}()")
        elif isinstance(node, ast.Attribute) and node.attr in DANGEROUS_ATTRS:
            reasons.append(f"access .{node.attr}")
    return sorted(set(reasons))


def trust_file(fname: str, force: bool = False):
    """Ghi hash file local vào trusted.json. force=True bỏ qua scanner (cần xác nhận)."""
    path = os.path.join(BIN_DIR, fname)
    if not os.path.isfile(path):
        klog("FAIL", "bs.trust", f"{fname}: no such file")
        return False

    reasons = scan_malicious(path)
    if reasons:
        if not force:
            klog("DENY", "bs.trust", f"{fname}: refused, scanner flagged: {', '.join(reasons)}")
            klog("INFO", "bs.trust", f"read the code, then use 'bin trust {fname} --force' if you accept the risk")
            return False
        print(f"Scanner flagged {fname}: {', '.join(reasons)}")
        if input("Bạn đã đọc code và muốn trust file này? (yes/no): ").strip().lower() != "yes":
            klog("INFO", "bs.trust", f"{fname}: cancelled")
            return False

    author = extract_bin_author(path)
    h = get_normalized_sha256(path)
    try:
        store = {}
        if os.path.exists(TRUST_STORE_PATH):
            with open(TRUST_STORE_PATH, "r", encoding="utf-8") as f:
                store = json.load(f)
        os.makedirs(os.path.dirname(TRUST_STORE_PATH), exist_ok=True)
        store.setdefault(author, {})[fname] = h
        with open(TRUST_STORE_PATH, "w", encoding="utf-8") as f:
            json.dump(store, f, indent=2)
        VALID_HASHES_BIN.setdefault(author, {})[fname] = h
        klog("OK", "bs.trust", f"{fname}: added to trust store (author={author})")
        return True
    except Exception as e:
        klog("FAIL", "bs.trust", f"{fname}: cannot update trust store: {e}")
        return False


def verify_bin_file(file_path: str, author: str) -> bool:
    fname = os.path.basename(file_path)
    expected = VALID_HASHES_BIN.get(author, {}).get(fname)
    if expected is None:
        return False
    got = get_normalized_sha256(file_path)
    if got != expected:
        klog("DENY", "bs.verify", f"{fname}: checksum mismatch")
        klog("INFO", "bs.verify", f"{fname}: computed = {got}")
        klog("INFO", "bs.verify", f"{fname}: expected = {expected}")
        return False
    return True


# ==============================================================================
# Mirrors
# ==============================================================================
def _to_raw(url: str) -> str:
    if "github.com" in url and "/blob/" in url:
        return url.replace("github.com", "raw.githubusercontent.com").replace("/blob/", "/")
    return url


def load_mirrors():
    global VALID_HASHES_BIN, AVAILABLE_PACKS, MIRROR_PACK_GROUPS, ONLINE
    VALID_HASHES_BIN = {}
    AVAILABLE_PACKS = {}
    MIRROR_PACK_GROUPS = {}

    urls = []
    if os.path.exists(MIRROR_LIST_PATH):
        try:
            with open(MIRROR_LIST_PATH, "r", encoding="utf-8") as f:
                urls = [l.strip() for l in f if l.strip() and not l.startswith("#")]
            klog("INFO", "bs.mirror", f"mirror.txt: {len(urls)} source(s) configured")
        except Exception as e:
            klog("FAIL", "bs.mirror", f"cannot read mirror.txt: {e}")

    if not urls:
        urls = [OFFICIAL_MIRROR_URL]
        try:
            os.makedirs(os.path.dirname(MIRROR_LIST_PATH), exist_ok=True)
            with open(MIRROR_LIST_PATH, "w", encoding="utf-8") as f:
                f.write(OFFICIAL_MIRROR_URL + "\n")
            klog("WARN", "bs.mirror", "mirror.txt empty, restored official mirror")
        except Exception as e:
            klog("FAIL", "bs.mirror", f"cannot write mirror.txt: {e}")

    for m_url in urls:
        try:
            fetch_url = _to_raw(m_url)
            resp = requests.get(fetch_url, timeout=6)
            resp.raise_for_status()
            mirror = json.loads(resp.text)

            name = mirror.get("name", "Unknown Mirror")
            bin_json_url = mirror.get("bin")
            pack_base = mirror.get("pack-url")
            kernel_map = mirror.get("kernel", {})
            klog("OK", "bs.mirror", f"connected to '{name}'")

            pack_list = []
            ver_url = kernel_map.get(ver)
            if ver_url:
                try:
                    r = requests.get(_to_raw(ver_url), timeout=6)
                    r.raise_for_status()
                    pack_list = json.loads(r.text).get("pack", [])
                    klog("OK", "bs.mirror", f"'{name}': kernel {ver} manifest loaded ({len(pack_list)} packs)")
                except Exception as e:
                    klog("FAIL", "bs.mirror", f"'{name}': kernel {ver} manifest unavailable: {e}")
            else:
                klog("WARN", "bs.mirror", f"'{name}': kernel {ver} not supported")

            MIRROR_PACK_GROUPS[name] = pack_list

            if not pack_base:
                pack_base = fetch_url.rsplit("/", 1)[0] + "/bin/"
            if not pack_base.endswith("/"):
                pack_base += "/"

            for item in pack_list:
                fname = item if item.endswith(".py") else item + ".py"
                AVAILABLE_PACKS.setdefault(fname, pack_base + fname)

            if bin_json_url:
                try:
                    r = requests.get(_to_raw(bin_json_url), timeout=6)
                    r.raise_for_status()
                    count = _merge_hashes(json.loads(r.text))
                    klog("OK", "bs.mirror", f"'{name}': {count} checksums loaded")
                except Exception as e:
                    klog("FAIL", "bs.mirror", f"'{name}': checksum list unavailable: {e}")

        except Exception as e:
            klog("FAIL", "bs.mirror", f"unreachable: {m_url} ({e})")

    if VALID_HASHES_BIN:
        ONLINE = True
        save_hash_cache()          # lưu hash thuần của mirror, trước khi trộn trusted.json
    else:
        ONLINE = False
        klog("WARN", "bs.mirror", "no mirror reachable, switching to OFFLINE mode")
        load_offline_hashes()

    load_trust_store()
    if not VALID_HASHES_BIN:
        klog("WARN", "bs.mirror", "no checksums available, all packs will be sandboxed or denied")


# ==============================================================================
# Sandbox
# ==============================================================================
def safe_import(name, *args, **kwargs):
    if name.split(".")[0] in BLACKLIST_MODULES:
        raise ImportError(f"import of '{name}' is blocked in sandbox")
    return builtins.__import__(name, *args, **kwargs)


_SAFE_NAMES = (
    "print", "len", "range", "str", "int", "float", "bool", "dict", "list",
    "tuple", "set", "abs", "min", "max", "sum", "sorted", "enumerate", "zip",
    "repr", "isinstance", "Exception", "ValueError", "TypeError", "KeyError",
    "IndexError", "__build_class__",
)


def _make_sandbox_env():
    safe = {n: getattr(builtins, n) for n in _SAFE_NAMES}
    safe["__import__"] = safe_import
    return {"__builtins__": safe, "__name__": "klpython_sandbox", "ENV": ENV}


# ==============================================================================
# Loader
# ==============================================================================
def load_bin_commands(sync: bool = True):
    """sync=True: tải lại mirror. sync=False: dùng index đang có trong RAM."""
    init_logging()
    COMMAND_SOURCE.clear()
    klog("INFO", "bs.core", f"KLPython Bin Service starting (kernel {ver})")
    os.makedirs(BIN_DIR, exist_ok=True)

    if sync or not VALID_HASHES_BIN:
        load_mirrors()
    else:
        klog("INFO", "bs.mirror", "using cached package index (no network)")

    mode = "online" if ONLINE else "offline"
    klog("INFO", "bs.core", f"scanning {BIN_DIR} [{mode}]")

    loaded = sandboxed = blocked = failed = 0

    for fname in sorted(os.listdir(BIN_DIR)):
        if not fname.endswith(".py"):
            continue

        path = os.path.join(BIN_DIR, fname)
        module_name = os.path.splitext(fname)[0]
        author = extract_bin_author(path)

        trusted = bool(VALID_HASHES_BIN) and verify_bin_file(path, author)
        if not trusted:
            reasons = scan_malicious(path)
            if reasons:
                klog("DENY", "bs.guard", f"{fname}: blocked, {', '.join(reasons)}")
                blocked += 1
                continue
            klog("WARN", "bs.guard", f"{fname}: unverified, running in sandbox")

        try:
            if trusted:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if not (spec and spec.loader):
                    raise ImportError("cannot create module spec")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                if hasattr(module, "register"):
                    _call_register(module.register, fname)
                    klog("OK", "bs.load", f"{fname}: loaded (verified, author={author})")
                    loaded += 1
                else:
                    klog("WARN", "bs.load", f"{fname}: no register() entry point, skipped")
            else:
                with open(path, "r", encoding="utf-8") as f:
                    code_text = f.read()
                env = _make_sandbox_env()
                exec(compile(code_text, path, "exec"), env)

                if "register" in env:
                    _call_register(env["register"], fname)
                    klog("SAND", "bs.load", f"{fname}: loaded (sandboxed)")
                    loaded += 1
                    sandboxed += 1
                else:
                    klog("WARN", "bs.load", f"{fname}: no register() entry point, skipped")

        except Exception as e:
            klog("FAIL", "bs.load", f"{fname}: {type(e).__name__}: {e}")
            failed += 1

    klog("INFO", "bs.core",
         f"summary: loaded={loaded} sandboxed={sandboxed} denied={blocked} failed={failed}")
    klog("OK", "bs.core", f"bin service ready ({mode})")
    klog("INFO", "bs.log", f"log written to {LAST_LOG_PATH}")
    if _archive_path:
        klog("INFO", "bs.log", f"archive: {_archive_path}")


def reload_bin(sync: bool = False):
    commands.clear()
    load_bin_commands(sync=sync)


# ==============================================================================
# Package manager: lệnh `bin`
# ==============================================================================
def _pack_name(name: str) -> str:
    name = os.path.basename(name)  # chặn path traversal
    return name if name.endswith(".py") else name + ".py"


def bin_command(args):
    sub = args[0] if args else ""
    rest = args[1:]

    if sub == "reload":
        reload_bin(sync=False)

    elif sub in ("update", "refresh"):
        klog("INFO", "bs.pm", "synchronizing package index...")
        reload_bin(sync=True)
        klog("OK", "bs.pm", f"index updated ({len(AVAILABLE_PACKS)} packages available)")

    elif sub in ("list", "search"):
        if not AVAILABLE_PACKS:
            klog("WARN", "bs.pm", "package index is empty, run 'bin update'")
            return
        installed = {f for f in os.listdir(BIN_DIR) if f.endswith(".py")} if os.path.isdir(BIN_DIR) else set()
        keyword = rest[0].lower() if rest else ""
        print(f"{'PACKAGE':<28}STATUS")
        for pkg in sorted(AVAILABLE_PACKS):
            if keyword and keyword not in pkg.lower():
                continue
            print(f"{pkg:<28}{'installed' if pkg in installed else 'available'}")

    elif sub in ("installed", "listbin"):
        if not os.path.isdir(BIN_DIR):
            klog("WARN", "bs.pm", f"{BIN_DIR} does not exist")
            return
        files = sorted(f for f in os.listdir(BIN_DIR) if f.endswith(".py"))
        if not files:
            klog("INFO", "bs.pm", "no packages installed")
            return
        print(f"{'PACKAGE':<28}{'AUTHOR':<20}STATE")
        for f in files:
            p = os.path.join(BIN_DIR, f)
            author = extract_bin_author(p)
            expected = VALID_HASHES_BIN.get(author, {}).get(f)
            state = "verified" if expected and expected == get_normalized_sha256(p) else "unverified"
            print(f"{f:<28}{author:<20}{state}")

    elif sub == "info" and rest:
        fname = _pack_name(rest[0])
        path = os.path.join(BIN_DIR, fname)
        if not os.path.isfile(path):
            klog("FAIL", "bs.pm", f"{fname}: not installed")
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            author = extract_bin_author(path)
            desc = re.search(r'^\s*(?:description|plugin_description)\s*=\s*["\'](.*?)["\']\s*$', text, re.M)
            vers = re.search(r'^\s*(?:version|plugin_version)\s*=\s*["\'](.*?)["\']\s*$', text, re.M)
            h = get_normalized_sha256(path)
            expected = VALID_HASHES_BIN.get(author, {}).get(fname)
            if expected is None:
                state = "unverified (not in checksum list)"
            elif expected == h:
                state = "verified (checksum match)"
            else:
                state = "MISMATCH (will be sandboxed or denied)"
            scan = scan_malicious(path)
            print(f"Package    : {fname}")
            print(f"Author     : {author}")
            print(f"Version    : {vers.group(1) if vers else 'n/a'}")
            print(f"Description: {desc.group(1) if desc else 'n/a'}")
            print(f"State      : {state}")
            print(f"Scanner    : {'clean' if not scan else 'flagged: ' + ', '.join(scan)}")
            print(f"SHA-256    : {h}")
        except Exception as e:
            klog("FAIL", "bs.pm", f"{fname}: cannot read metadata: {e}")

    elif sub in ("install", "add") and rest:
        fname = _pack_name(rest[0])
        if fname not in AVAILABLE_PACKS:
            klog("FAIL", "bs.pm", f"{fname}: not found in package index (try 'bin list')")
            return
        target = os.path.join(BIN_DIR, fname)
        tmp = target + ".tmp"
        klog("INFO", "bs.pm", f"{'upgrading' if os.path.exists(target) else 'installing'} {fname}...")
        try:
            os.makedirs(BIN_DIR, exist_ok=True)
            resp = requests.get(AVAILABLE_PACKS[fname], timeout=10)
            resp.raise_for_status()
            with open(tmp, "wb") as f:
                f.write(resp.content)

            author = extract_bin_author(tmp)
            expected = VALID_HASHES_BIN.get(author, {}).get(fname)
            got = get_normalized_sha256(tmp)

            if expected is None:
                klog("WARN", "bs.pm", f"{fname}: no checksum in index, package will be unverified")
            elif expected != got:
                klog("DENY", "bs.pm", f"{fname}: checksum mismatch, install aborted")
                os.remove(tmp)
                return

            os.replace(tmp, target)
            klog("OK", "bs.pm", f"{fname}: installed ({got[:12]}...)")
            reload_bin(sync=False)
        except Exception as e:
            klog("FAIL", "bs.pm", f"{fname}: install failed: {e}")
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    elif sub in ("uninstall", "remove", "del") and rest:
        fname = _pack_name(rest[0])
        target = os.path.join(BIN_DIR, fname)
        if not os.path.isfile(target):
            klog("FAIL", "bs.pm", f"{fname}: not installed")
            return
        try:
            os.remove(target)
            klog("OK", "bs.pm", f"{fname}: removed")
            reload_bin(sync=False)
        except Exception as e:
            klog("FAIL", "bs.pm", f"{fname}: cannot remove: {e}")

    elif sub == "trust" and rest:
        force = "--force" in rest
        names = [r for r in rest if not r.startswith("--")]
        if names and trust_file(_pack_name(names[0]), force=force):
            reload_bin(sync=False)

    elif sub == "log":
        try:
            with open(LAST_LOG_PATH, "r", encoding="utf-8") as f:
                print(f.read())
        except Exception as e:
            klog("FAIL", "bs.pm", f"cannot read {LAST_LOG_PATH}: {e}")

    else:
        print("""Usage: bin <command> [package]

  list [keyword]          list packages in the mirror index
  installed               list locally installed packages
  info <pkg>              show metadata, checksum state and scanner result
  install <pkg>           install or upgrade a package (checksum verified)
  uninstall <pkg>         remove a package
  trust <pkg> [--force]   add a local package to trusted.json
  update                  synchronize package index from mirrors
  reload                  reload packages from usr/bin (no network)
  log                     show the last boot log""")


# ==============================================================================
# Shell
# ==============================================================================
print(r"""
 _________________________________________________________________________
|________________________________Welcome__________________________________|
|                       Welcome klpython terminal                         |
|                     ┌──────────────────────────┐                        |
|                     │      __                  │                        |
|                     │     |  \                 │                        |
|                     │      \$$\                │                        |
|                     │       \$$\               │                        |
|                     │        >$$\              │                        |
|                     │       /  $$              │                        |
|                     │      /  $$               │                        |
|                     │     |  $$     _________  │                        |
|                     │      \$$     |         \ │                        |
|                     │              \$$$$$$$$$$ │                        |
|                     └──────────────────────────┘                        |
|          create at 8/1/2026 Shell by longtrinh2666 on github.           |
|_________________________________________________________________________|
""")

load_bin_commands(sync=True)

while run:
    os.environ["PWD"] = os.getcwd()
    PWD = os.environ["PWD"]
    try:
        user_input = input(f"{username}@{platform.node()}: {PWD}# ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if not user_input:
        continue

    try:
        parts = shlex.split(user_input)
    except ValueError as e:
        print("E: Invalid syntax:", e)
        continue
    if not parts:
        continue

    cmd = parts[0].lower()
    args = parts[1:]
    flog("INFO", "shell", f"{username}: {PWD}# {user_input}")

    if cmd.startswith("#"):
        continue
    elif cmd == "bin":
        bin_command(args)
    elif cmd in commands:
        run_command(cmd, args)
    else:
        print(f"{cmd}: command not found")
        flog("WARN", "shell", f"{cmd}: command not found")