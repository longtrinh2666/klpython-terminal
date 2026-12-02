author = "longtrinh2666"
version = "1.0.0"
description = "Conditional blocks (if / elif / else) for .kl scripts"

import os
import re
import shlex

_VAR = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
TRUE_WORDS = ("true", "1", "yes", "on")
FALSE_WORDS = ("false", "0", "no", "off", "")


def _split(line):
    # On Windows, POSIX mode would swallow backslashes in paths.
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

    def run_block(block, executor):
        """Run a block. Returns 'break', 'continue' or None."""
        if not block:
            return None
        if executor is not None:
            return executor(block)

        # Flat fallback used when no script engine is supplied.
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
                print(f"if: {parts[0]}: command not found")
        return None

    def if_cmd(args, block=None, elif_branches=None, else_block=None, custom_env=None, executor=None):
        env = custom_env if custom_env is not None else base_env
        if not args:
            print("usage: if <condition>   (use inside .kl scripts)")
            return None

        tokens = list(args)
        if tokens and tokens[-1] == "then":
            tokens.pop()
        cond = " ".join(tokens).strip()

        if block is None and not elif_branches and not else_block:
            print("if: only valid inside a .kl script block")
            return None

        if eval_condition(cond, env):
            return run_block(block, executor)

        for e_cond, e_block in (elif_branches or []):
            if eval_condition(e_cond, env):
                return run_block(e_block, executor)

        return run_block(else_block, executor)

    commands["if"] = if_cmd
