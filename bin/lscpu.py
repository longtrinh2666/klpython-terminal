author = "longtrinh2666"

import os
import sys
import platform

# ---------------------------------------------------------------
# Linux: đọc /proc/cpuinfo và /sys
# ---------------------------------------------------------------
def _read(path, default=None):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except Exception:
        return default


def _parse_cpuinfo():
    """Trả về list dict, mỗi dict là 1 logical CPU."""
    cpus, cur = [], {}
    text = _read("/proc/cpuinfo", "")
    for line in text.splitlines():
        if not line.strip():
            if cur:
                cpus.append(cur)
                cur = {}
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            cur[k.strip()] = v.strip()
    if cur:
        cpus.append(cur)
    return cpus


def _fmt_size(n):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:g} {unit}" if unit == "B" else f"{n:.0f} {unit}" if n == int(n) else f"{n:.1f} {unit}"
        n /= 1024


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
    if "cpu family" in first:
        info["CPU family"] = first["cpu family"]
    if "model" in first:
        info["Model"] = first["model"]
    if "stepping" in first:
        info["Stepping"] = first["stepping"]
    if "CPU part" in first:
        info["CPU part"] = first["CPU part"]

    # --- Topology ---
    pairs = {(c.get("physical id"), c.get("core id")) for c in cpus if "core id" in c}
    sockets = {c.get("physical id") for c in cpus if "physical id" in c}
    if pairs:
        n_cores = len(pairs)
        n_sockets = max(len(sockets), 1)
        info["Thread(s) per core"] = max(logical // n_cores, 1)
        info["Core(s) per socket"] = n_cores // n_sockets
        info["Socket(s)"] = n_sockets
    else:  # ARM / không có core id
        info["Thread(s) per core"] = 1
        info["Core(s) per socket"] = logical
        info["Socket(s)"] = 1

    # --- Tần số ---
    fmax = _read("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    fmin = _read("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_min_freq")
    if fmax:
        info["CPU max MHz"] = f"{int(fmax) / 1000:.4f}"
    if fmin:
        info["CPU min MHz"] = f"{int(fmin) / 1000:.4f}"
    cur_mhz = first.get("cpu MHz")
    if cur_mhz:
        info["CPU MHz"] = cur_mhz
    if "bogomips" in first:
        info["BogoMIPS"] = first["bogomips"]

    # --- Cache: đếm số instance duy nhất qua shared_cpu_list ---
    caches = {}  # (level, type) -> {shared_list: size_bytes}
    base = "/sys/devices/system/cpu"
    try:
        cpu_dirs = [d for d in os.listdir(base) if d.startswith("cpu") and d[3:].isdigit()]
    except Exception:
        cpu_dirs = []
    for d in cpu_dirs:
        cdir = f"{base}/{d}/cache"
        if not os.path.isdir(cdir):
            continue
        for idx in os.listdir(cdir):
            if not idx.startswith("index"):
                continue
            p = f"{cdir}/{idx}"
            level = _read(f"{p}/level")
            ctype = _read(f"{p}/type")
            size = _read(f"{p}/size")
            shared = _read(f"{p}/shared_cpu_list", d)
            if not (level and size):
                continue
            mult = {"K": 1024, "M": 1024**2, "G": 1024**3}.get(size[-1].upper(), 1)
            val = int(size[:-1]) * mult if size[-1].isalpha() else int(size)
            caches.setdefault((level, ctype), {})[shared] = val
    for (level, ctype) in sorted(caches):
        inst = caches[(level, ctype)]
        size = next(iter(inst.values()))
        suffix = {"Data": "d", "Instruction": "i"}.get(ctype, "")
        info[f"L{level}{suffix} cache"] = f"{_fmt_size(size * len(inst))} ({len(inst)} instance{'s' if len(inst) > 1 else ''})"

    flags = first.get("flags") or first.get("Features")
    if flags:
        info["Flags"] = flags
    return info


# ---------------------------------------------------------------
# Windows: ctypes (WinAPI) + winreg (registry)
# ---------------------------------------------------------------
def _win_info():
    import ctypes
    from ctypes import wintypes
    import winreg

    info = {}
    logical = os.cpu_count() or 1

    info["Architecture"] = platform.machine()
    info["Byte Order"] = "Little Endian"
    info["CPU(s)"] = logical

    # --- Registry: tên, hãng, MHz, family/model/stepping ---
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        def rv(name):
            try:
                return winreg.QueryValueEx(k, name)[0]
            except OSError:
                return None
        info["Vendor ID"] = (rv("VendorIdentifier") or "?").strip()
        info["Model name"] = (rv("ProcessorNameString") or "?").strip()
        ident = rv("Identifier") or ""  # "Intel64 Family 6 Model 158 Stepping 10"
        parts = ident.split()
        for key, label in (("Family", "CPU family"), ("Model", "Model"), ("Stepping", "Stepping")):
            if key in parts:
                i = parts.index(key)
                if i + 1 < len(parts):
                    info[label] = parts[i + 1]
        mhz = rv("~MHz")
        if mhz:
            info["CPU MHz"] = f"{mhz:.4f}"
        winreg.CloseKey(k)
    except Exception:
        info.setdefault("Model name", platform.processor() or "?")

    # --- GetLogicalProcessorInformation: core / socket / cache ---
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
    kernel32.GetLogicalProcessorInformation(None, ctypes.byref(length))  # lấy size cần thiết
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

    tname = {0: "", 1: "i", 2: "d", 3: ""}  # unified / instruction / data / trace
    for (level, ctype) in sorted(caches):
        sizes = caches[(level, ctype)]
        info[f"L{level}{tname.get(ctype, '')} cache"] = \
            f"{_fmt_size(sum(sizes))} ({len(sizes)} instance{'s' if len(sizes) > 1 else ''})"

    # --- Flags: IsProcessorFeaturePresent ---
    feats = {6: "sse", 10: "sse2", 13: "sse3", 36: "ssse3", 37: "sse4_1", 38: "sse4_2",
             39: "avx", 40: "avx2", 41: "avx512f", 12: "nx", 17: "vmx?", 7: "3dnow",
             8: "rdtsc", 9: "pae", 14: "cx8", 16: "cx16", 27: "xsave"}
    present = [name for code, name in feats.items()
               if kernel32.IsProcessorFeaturePresent(code) and not name.endswith("?")]
    if present:
        info["Flags"] = " ".join(present)
    return info


# ---------------------------------------------------------------
# Lệnh lscpu
# ---------------------------------------------------------------
def lscpu(args=None, *_, **__):
    # args có thể là list, string hoặc None tuỳ cách terminal gọi lệnh
    if isinstance(args, str):
        args = args.split()
    args = args or []
    show_flags = "-f" in args or "--flags" in args

    try:
        if sys.platform.startswith("win"):
            info = _win_info()
        elif sys.platform.startswith("linux"):
            info = _linux_info()
        else:
            print(f"lscpu: chưa hỗ trợ hệ điều hành '{sys.platform}'")
            return
    except Exception as e:
        print("lscpu: lỗi khi đọc thông tin CPU:", e)
        return

    flags = info.pop("Flags", None)
    width = max(len(k) for k in info) + 1
    for k, v in info.items():
        print(f"{(k + ':').ljust(width + 1)}{v}")
    if flags:
        if show_flags:
            print(f"{'Flags:'.ljust(width + 1)}{flags}")
        else:
            print(f"{'Flags:'.ljust(width + 1)}(dùng 'lscpu -f' để xem {len(flags.split())} flags)")


def register(commands, ENV=None):
    commands["lscpu"] = lscpu