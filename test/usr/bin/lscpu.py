author = "longtrinh2666"
version = "1.0.0"
description = "Show CPU information without calling external tools (Linux and Windows)"
permissions = ["native", "exec"]


import os
import platform
import sys


# ---------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------
def _read(path, default=None):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return default


def _fmt_size(n):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:.0f} {unit}" if n == int(n) else f"{n:.1f} {unit}"
        n /= 1024


def _plural(n, word):
    return f"{n} {word}{'s' if n != 1 else ''}"


# ---------------------------------------------------------------
# Linux: /proc/cpuinfo and /sys
# ---------------------------------------------------------------
def _parse_cpuinfo():
    """Return a list of dicts, one per logical CPU."""
    cpus, cur = [], {}
    for line in _read("/proc/cpuinfo", "").splitlines():
        if not line.strip():
            if cur:
                cpus.append(cur)
                cur = {}
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            cur[key.strip()] = value.strip()
    if cur:
        cpus.append(cur)
    return cpus


def _linux_cache(info):
    base = "/sys/devices/system/cpu"
    caches = {}  # (level, type) -> {shared_cpu_list: size_bytes}
    try:
        cpu_dirs = [d for d in os.listdir(base) if d.startswith("cpu") and d[3:].isdigit()]
    except OSError:
        return

    for d in cpu_dirs:
        cdir = f"{base}/{d}/cache"
        if not os.path.isdir(cdir):
            continue
        for idx in os.listdir(cdir):
            if not idx.startswith("index"):
                continue
            p = f"{cdir}/{idx}"
            level, ctype = _read(f"{p}/level"), _read(f"{p}/type")
            size, shared = _read(f"{p}/size"), _read(f"{p}/shared_cpu_list", d)
            if not (level and size):
                continue
            try:
                mult = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}.get(size[-1].upper(), 1)
                value = int(size[:-1]) * mult if size[-1].isalpha() else int(size)
            except ValueError:
                continue
            caches.setdefault((level, ctype), {})[shared] = value

    for (level, ctype) in sorted(caches):
        inst = caches[(level, ctype)]
        size = next(iter(inst.values()))
        suffix = {"Data": "d", "Instruction": "i"}.get(ctype, "")
        info[f"L{level}{suffix} cache"] = f"{_fmt_size(size * len(inst))} ({_plural(len(inst), 'instance')})"


def _linux_info():
    info = {}
    cpus = _parse_cpuinfo()
    first = cpus[0] if cpus else {}
    logical = os.cpu_count() or len(cpus) or 1

    info["Architecture"] = platform.machine()
    info["Byte Order"] = "Little Endian" if sys.byteorder == "little" else "Big Endian"
    info["CPU(s)"] = logical

    online = _read("/sys/devices/system/cpu/online")
    if online:
        info["On-line CPU(s) list"] = online

    info["Vendor ID"] = first.get("vendor_id") or first.get("CPU implementer") or first.get("Hardware", "?")
    info["Model name"] = (first.get("model name") or first.get("Hardware")
                          or first.get("Processor") or first.get("cpu model") or "?")
    for key, label in (("cpu family", "CPU family"), ("model", "Model"),
                       ("stepping", "Stepping"), ("CPU part", "CPU part")):
        if key in first:
            info[label] = first[key]

    pairs = {(c.get("physical id"), c.get("core id")) for c in cpus if "core id" in c}
    sockets = {c.get("physical id") for c in cpus if "physical id" in c}
    if pairs:
        n_cores = len(pairs)
        n_sockets = max(len(sockets), 1)
        info["Thread(s) per core"] = max(logical // n_cores, 1)
        info["Core(s) per socket"] = max(n_cores // n_sockets, 1)
        info["Socket(s)"] = n_sockets
    else:  # ARM and similar: no core id, treat every logical CPU as a core
        info["Thread(s) per core"] = 1
        info["Core(s) per socket"] = logical
        info["Socket(s)"] = 1

    fmax = _read("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    fmin = _read("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_min_freq")
    try:
        if fmax:
            info["CPU max MHz"] = f"{int(fmax) / 1000:.4f}"
        if fmin:
            info["CPU min MHz"] = f"{int(fmin) / 1000:.4f}"
    except ValueError:
        pass
    if first.get("cpu MHz"):
        info["CPU MHz"] = first["cpu MHz"]
    if "bogomips" in first:
        info["BogoMIPS"] = first["bogomips"]

    _linux_cache(info)

    flags = first.get("flags") or first.get("Features")
    if flags:
        info["Flags"] = flags
    return info


# ---------------------------------------------------------------
# Windows: WinAPI through ctypes + registry
# ---------------------------------------------------------------
# IsProcessorFeaturePresent codes
_WIN_FEATURES = {
    2: "cx8", 3: "mmx", 6: "sse", 7: "3dnow", 8: "tsc", 9: "pae", 10: "sse2",
    12: "nx", 13: "sse3", 14: "cx16", 17: "xsave", 36: "ssse3", 37: "sse4_1",
    38: "sse4_2", 39: "avx", 40: "avx2", 41: "avx512f",
}


def _win_info():
    import ctypes
    from ctypes import wintypes
    import winreg

    info = {}
    logical = os.cpu_count() or 1

    info["Architecture"] = platform.machine()
    info["Byte Order"] = "Little Endian"
    info["CPU(s)"] = logical

    # Registry: name, vendor, base clock, family/model/stepping
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")

        def value(name):
            try:
                return winreg.QueryValueEx(key, name)[0]
            except OSError:
                return None

        info["Vendor ID"] = (value("VendorIdentifier") or "?").strip()
        info["Model name"] = (value("ProcessorNameString") or "?").strip()
        parts = (value("Identifier") or "").split()  # "Intel64 Family 6 Model 158 Stepping 10"
        for word, label in (("Family", "CPU family"), ("Model", "Model"), ("Stepping", "Stepping")):
            if word in parts and parts.index(word) + 1 < len(parts):
                info[label] = parts[parts.index(word) + 1]
        mhz = value("~MHz")
        if mhz:
            info["CPU MHz"] = f"{mhz:.4f}"
        winreg.CloseKey(key)
    except OSError:
        info.setdefault("Model name", platform.processor() or "?")

    class CACHE_DESC(ctypes.Structure):
        _fields_ = [("Level", ctypes.c_ubyte), ("Associativity", ctypes.c_ubyte),
                    ("LineSize", ctypes.c_ushort), ("Size", wintypes.DWORD),
                    ("Type", wintypes.DWORD)]

    class UNION(ctypes.Union):
        _fields_ = [("Cache", CACHE_DESC), ("Reserved", ctypes.c_ulonglong * 2)]

    class SLPI(ctypes.Structure):
        _fields_ = [("ProcessorMask", ctypes.c_size_t),
                    ("Relationship", wintypes.DWORD),
                    ("u", UNION)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    length = wintypes.DWORD(0)
    kernel32.GetLogicalProcessorInformation(None, ctypes.byref(length))  # query required size
    n = length.value // ctypes.sizeof(SLPI)
    arr = (SLPI * max(n, 1))()

    cores = sockets = 0
    caches = {}  # (level, type) -> [sizes]
    if n and kernel32.GetLogicalProcessorInformation(arr, ctypes.byref(length)):
        for i in range(n):
            e = arr[i]
            if e.Relationship == 0:      # RelationProcessorCore
                cores += 1
            elif e.Relationship == 3:    # RelationProcessorPackage
                sockets += 1
            elif e.Relationship == 2:    # RelationCache
                c = e.u.Cache
                caches.setdefault((c.Level, c.Type), []).append(c.Size)

    cores = cores or logical
    sockets = sockets or 1
    info["Thread(s) per core"] = max(logical // cores, 1)
    info["Core(s) per socket"] = max(cores // sockets, 1)
    info["Socket(s)"] = sockets

    suffix = {0: "", 1: "i", 2: "d", 3: ""}  # unified / instruction / data / trace
    for (level, ctype) in sorted(caches):
        sizes = caches[(level, ctype)]
        info[f"L{level}{suffix.get(ctype, '')} cache"] = \
            f"{_fmt_size(sum(sizes))} ({_plural(len(sizes), 'instance')})"

    present = [name for code, name in _WIN_FEATURES.items()
               if kernel32.IsProcessorFeaturePresent(code)]
    if present:
        info["Flags"] = " ".join(present)
    return info


# ---------------------------------------------------------------
# Command
# ---------------------------------------------------------------
def lscpu(args=None, *_, **__):
    if isinstance(args, str):
        args = args.split()
    args = args or []

    if "-h" in args or "--help" in args:
        print("usage: lscpu [-f]")
        print("  -f, --flags   also print the CPU flags")
        return
    show_flags = "-f" in args or "--flags" in args

    try:
        if sys.platform.startswith("win"):
            info = _win_info()
        elif sys.platform.startswith("linux"):
            info = _linux_info()
        else:
            print(f"lscpu: unsupported operating system '{sys.platform}'")
            return
    except Exception as e:
        print(f"lscpu: cannot read CPU information: {e}")
        return

    flags = info.pop("Flags", None)
    width = max(len(k) for k in info) + 2
    for key, val in info.items():
        print(f"{(key + ':').ljust(width)}{val}")
    if flags:
        text = flags if show_flags else f"({len(flags.split())} flags, use 'lscpu -f' to list them)"
        print(f"{'Flags:'.ljust(width)}{text}")


def register(commands, ENV=None):
    commands["lscpu"] = lscpu
