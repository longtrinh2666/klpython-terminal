author = "longtrinh2666"
version = "1.0.0"
description = "Run .py, .sh, .bat, .exe, .com and .kl script files"

import os
import platform
import re
import shlex
import subprocess
import sys

_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _split(line):
    posix = os.name != "nt"
    parts = shlex.split(line, posix=posix)
    if not posix:
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def detect_file_type_by_shebang(filename):
    try:
        with open(filename, "r", encoding="utf-8", errors="ignore") as f:
            for _ in range(5):
                line = f.readline()
                if not line:
                    break
                stripped = line.strip()
                if stripped.startswith("#!"):
                    shebang = stripped[2:].strip().lower()
                    if "bash" in shebang or shebang in ("/bin/sh", "sh"):
                        return "shell"
                    if "bin/run" in shebang or shebang.endswith("/run"):
                        return "klscript"
                    if "python" in shebang:
                        return "python"
    except OSError:
        pass
    return None


def _collect_block(lines, i):
    """Collect the indented body that starts at lines[i]. Returns (body, next_index)."""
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


def _strip_colon(text):
    text = text.strip()
    return text[:-1].rstrip() if text.endswith(":") else text


def run_klscript(lines, commands, ENV):
    def need(name):
        if name not in commands:
            print(f"run: '{name}' is not available (install the '{name}' package)")
            return False
        return True

    def execute(block_lines):
        """Execute script lines. Returns 'break', 'continue' or None."""
        i = 0
        while i < len(block_lines):
            raw = block_lines[i].rstrip("\r\n")
            s = raw.strip()

            if not s or s.startswith("#"):
                i += 1
                continue

            if s in ("break", "continue"):
                return s

            if s.startswith("elif ") or s == "else:" or s.startswith("else"):
                print(f"run: syntax error near '{s.split()[0]}' without a matching if")
                i += 1
                continue

            if s.startswith("if "):
                cond = _strip_colon(s[3:])
                body, i = _collect_block(block_lines, i + 1)
                elifs, else_block = [], None
                while i < len(block_lines):
                    nxt = block_lines[i].strip()
                    if not nxt or nxt.startswith("#"):
                        i += 1
                        continue
                    if nxt.startswith("elif "):
                        e_body, i = _collect_block(block_lines, i + 1)
                        elifs.append((_strip_colon(nxt[5:]), e_body))
                    elif nxt in ("else:", "else"):
                        else_block, i = _collect_block(block_lines, i + 1)
                    else:
                        break
                if need("if"):
                    res = commands["if"]([cond], body, elifs, else_block, ENV, execute)
                    if res in ("break", "continue"):
                        return res
                continue

            if s.startswith("while "):
                cond = _strip_colon(s[6:])
                body, i = _collect_block(block_lines, i + 1)
                if need("while"):
                    commands["while"]([cond], body, ENV, execute)
                continue

            if _ASSIGN.match(s) and not s.startswith("export"):
                key, value = s.split("=", 1)
                try:
                    value = " ".join(_split(value))
                except ValueError:
                    value = value.strip()
                ENV[key.strip()] = value
                os.environ[key.strip()] = value
                i += 1
                continue

            try:
                parts = _split(s)
            except ValueError as e:
                print(f"run: syntax error: {e}")
                i += 1
                continue
            if parts:
                if parts[0] in commands:
                    commands[parts[0]](parts[1:])
                else:
                    print(f"run: {parts[0]}: command not found")
            i += 1
        return None

    signal = execute(lines)
    if signal:
        print(f"run: '{signal}' used outside of a loop")


def run_file(filename, commands, ENV):
    if not os.path.exists(filename):
        print(f"run: {filename}: No such file or directory")
        return
    if os.path.isdir(filename):
        print(f"run: {filename}: Is a directory")
        return

    ext = os.path.splitext(filename)[1].lower()
    shebang = detect_file_type_by_shebang(filename)
    system = platform.system()

    def report(proc):
        if proc.returncode != 0:
            print(f"run: {filename}: exited with status {proc.returncode}")

    try:
        if shebang == "klscript" or ext == ".kl":
            with open(filename, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            run_klscript(lines, commands, ENV)

        elif shebang == "shell" or ext == ".sh":
            if system in ("Linux", "Darwin"):
                report(subprocess.run(["bash", filename]))
            else:
                print("run: shell scripts are not supported on this operating system")

        elif shebang == "python" or ext == ".py":
            report(subprocess.run([sys.executable, filename]))

        elif ext in (".exe", ".com") and system == "Windows":
            report(subprocess.run([filename]))

        elif ext == ".bat" and system == "Windows":
            report(subprocess.run(["cmd", "/c", filename]))

        else:
            print(f"run: {filename}: unsupported or unrecognized file type")

    except FileNotFoundError as e:
        print(f"run: {e.filename or filename}: command not found")
    except OSError as e:
        print(f"run: {filename}: {e.strerror or e}")


def register(commands, ENV):
    def run_command(args):
        if not args:
            print("usage: run <file>")
            return
        run_file(" ".join(args) if not os.path.exists(args[0]) else args[0], commands, ENV)

    commands["run"] = run_command
    commands["bash"] = run_command
    commands["./"] = run_command
