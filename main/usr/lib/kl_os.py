
import builtins
import os as _real_os
import sys
import types


def install(root_dir):
    """Install KLPython virtual filesystem inside this worker."""

    root = _real_os.path.realpath(root_dir)
    original_open = builtins.open

    # Python runtime directories that packages may need to access.
    runtime_roots = [
        _real_os.path.realpath(p)
        for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)
        if p
    ]

    runtime_roots += [
        _real_os.path.realpath(p)
        for p in sys.path
        if p and _real_os.path.exists(p)
    ]

    def inside(path, base):
        try:
            return _real_os.path.commonpath((path, base)) == base
        except (ValueError, OSError):
            return False

    def expand_home(path):
        """Expand ~ using the HOME environment variable."""
        if isinstance(path, bytes):
            raw = _real_os.fsdecode(path)
            is_bytes = True
        else:
            raw = path
            is_bytes = False

        if raw == "~":
            raw = _real_os.environ.get("HOME", "/")
        elif raw.startswith("~/") or raw.startswith("~\\"):
            home = _real_os.environ.get("HOME", "/")
            raw = _real_os.path.join(home, raw[2:])

        return _real_os.fsencode(raw) if is_bytes else raw

    def resolve(path):
        if isinstance(path, int):
            return path

        raw = _real_os.fspath(path)
        raw = expand_home(raw)

        is_bytes = isinstance(raw, bytes)
        if is_bytes:
            raw = _real_os.fsdecode(raw)

        physical = _real_os.path.realpath(raw)

        # Paths already inside KLPython remain unchanged.
        if inside(physical, root):
            result = physical

        # Python runtime paths remain accessible.
        elif _real_os.path.isabs(raw) and any(
            inside(physical, base) for base in runtime_roots
        ):
            result = physical

        # Explicit Windows drive paths and UNC paths are not virtual paths.
        elif _real_os.name == "nt" and (
            _real_os.path.splitdrive(raw)[0]
            or raw.startswith("\\\\")
        ):
            result = physical

        # Absolute paths are interpreted relative to KLPython root.
        elif raw.startswith(("/", "\\")):
            relative = raw.lstrip("/\\")
            result = _real_os.path.realpath(
                _real_os.path.join(root, relative)
            )

        # Relative paths are interpreted from current working directory.
        else:
            result = _real_os.path.realpath(
                _real_os.path.join(_real_os.getcwd(), raw)
            )

        # Reject paths outside the virtual filesystem and runtime.
        if not inside(result, root) and not any(
            inside(result, base) for base in runtime_roots
        ):
            raise PermissionError(
                f"path outside KLPython filesystem: {raw}"
            )

        return _real_os.fsencode(result) if is_bytes else result

    # ------------------------------------------------------------------
    # open()
    # ------------------------------------------------------------------

    def vfs_open(file, *args, **kwargs):
        return original_open(resolve(file), *args, **kwargs)

    builtins.open = vfs_open

    # ------------------------------------------------------------------
    # os module wrapper
    # ------------------------------------------------------------------

    wrapper = types.ModuleType("os")
    wrapper.__dict__.update(_real_os.__dict__)

    def wrap_path_function(name):
        original = getattr(_real_os, name)

        def wrapped(path, *args, **kwargs):
            return original(resolve(path), *args, **kwargs)

        return wrapped

    for name in (
        "listdir",
        "scandir",
        "stat",
        "lstat",
        "access",
        "mkdir",
        "makedirs",
        "remove",
        "unlink",
        "rmdir",
        "chdir",
        "chmod",
        "utime",
        "truncate",
        "open",
    ):
        if hasattr(_real_os, name):
            setattr(wrapper, name, wrap_path_function(name))

    # Functions accepting two paths.
    def make_two_path_function(fn):
        def wrapped(src, dst, *args, **kwargs):
            return fn(
                resolve(src),
                resolve(dst),
                *args,
                **kwargs
            )
        return wrapped

    for name in ("rename", "replace"):
        if hasattr(_real_os, name):
            setattr(
                wrapper,
                name,
                make_two_path_function(getattr(_real_os, name))
            )

    # ------------------------------------------------------------------
    # os.walk()
    # ------------------------------------------------------------------

    original_walk = _real_os.walk

    def vfs_walk(top, *args, **kwargs):
        return original_walk(resolve(top), *args, **kwargs)

    wrapper.walk = vfs_walk

    # ------------------------------------------------------------------
    # os.path wrapper
    # ------------------------------------------------------------------

    path_wrapper = types.ModuleType(_real_os.path.__name__)
    path_wrapper.__dict__.update(_real_os.path.__dict__)

    def make_path_function(fn):
        def wrapped(path, *args, **kwargs):
            return fn(resolve(path), *args, **kwargs)
        return wrapped

    for name in (
        "exists",
        "lexists",
        "isfile",
        "isdir",
        "islink",
        "getsize",
        "getmtime",
        "getatime",
        "getctime",
    ):
        if hasattr(_real_os.path, name):
            setattr(
                path_wrapper,
                name,
                make_path_function(getattr(_real_os.path, name))
            )

    path_wrapper.expanduser = lambda path: expand_home(path)
    path_wrapper.abspath = lambda path: resolve(path)
    path_wrapper.realpath = lambda path, *a, **kw: resolve(path)

    wrapper.path = path_wrapper

    # ------------------------------------------------------------------
    # Virtual current working directory
    # ------------------------------------------------------------------

    real_getcwd = _real_os.getcwd

    def virtual_getcwd():
        current = real_getcwd()
        relative = _real_os.path.relpath(current, root)

        if relative == ".":
            return "/"

        return "/" + relative.replace("\\", "/")

    wrapper.getcwd = virtual_getcwd

    # ------------------------------------------------------------------
    # Register wrapper
    # ------------------------------------------------------------------

    sys.modules["os"] = wrapper
    sys.modules["os.path"] = path_wrapper

    return wrapper
