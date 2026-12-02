author = "longtrinh2666"
version = "1.0.0"
description = "Loop blocks (while) for .kl scripts"

import os
import re
import shlex

_VAR = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
TRUE_WORDS = ("true", "1", "yes", "on")
FALSE_WORDS = ("false", "0", "no", "off", "")
MAX_LOOPS = 10000  # safety limit against endless loops


def _split(line):
    posix = os.name != "nt"
    parts = shlex.split(line, posix=posix)
    if not posix:
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def _number(text):
    try:
        return float(text)
    except ValueError:
        return None


def eval_condition(cond_raw, env):
    cond = cond_raw.strip()
    low = cond.lower()
    if low in TRUE_WORDS:
        return True
    if low in FALSE_WORDS:
        return False

    # Substitute whole variable names only; unknown variables become empty, like a shell.
    cond = _VAR.sub(lambda m: str(env.get(m.group(1) or m.group(2), "")), cond)

    low = cond.strip().lower()
    if low in TRUE_WORDS:
        return True
    if low in FALSE_WORDS:
        return False

    for op in ("==", "!=", ">=", "<=", ">", "<"):
        if op in cond:
            left, right = cond.split(op, 1)
            left = left.strip().strip("\"'")
            right = right.strip().strip("\"'")
            ln, rn = _number(left), _number(right)
            if ln is not None and rn is not None:
                left, right = ln, rn
            if op == "==":
                return left == right
            if op == "!=":
                return left != right
            if op == ">":
                return left > right
            if op == "<":
                return left < right
            if op == ">=":
                return left >= right
            return left <= right
    return False


def register(commands, ENV=None):
    base_env = ENV if ENV is not None else {}

    def run_flat(block):
        for line in block:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line in ("break", "continue"):
                return line
            parts = _split(line)
            if not parts:
                continue
            if parts[0] in commands:
                commands[parts[0]](parts[1:])
            else:
                print(f"while: {parts[0]}: command not found")
        return None

    def while_cmd(args, block=None, custom_env=None, block_executor=None):
        env = custom_env if custom_env is not None else base_env
        if not args or not block:
            print("usage: while <condition>   (use inside .kl scripts)")
            return

        cond = " ".join(args).strip()
        runner = block_executor if block_executor is not None else run_flat
        count = 0

        while eval_condition(cond, env):
            if count >= MAX_LOOPS:
                print(f"while: loop limit ({MAX_LOOPS}) reached, stopping")
                break
            result = runner(block)
            if result == "break":
                break
            count += 1

    commands["while"] = while_cmd
