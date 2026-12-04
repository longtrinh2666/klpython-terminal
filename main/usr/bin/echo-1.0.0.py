author = "longtrinh2666"
version = "1.0.0"
description = "Print text, expand variables, redirect output to a file"
permissions = ["native", "exec"]


import os
import re

_VAR = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)|\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def register(commands, ENV=None):
    env = ENV if ENV is not None else {}

    def expand(token):
        def lookup(m):
            name = m.group(1) or m.group(2)
            if name in env:
                return str(env[name])
            return os.environ.get(name, "")
        return _VAR.sub(lookup, token)

    def echo(args):
        if not args:
            print()
            return

        mode = None
        idx = None
        if ">>" in args:
            mode, idx = "a", args.index(">>")
        elif ">" in args:
            mode, idx = "w", args.index(">")

        if mode is None:
            print(" ".join(expand(a) for a in args))
            return

        if idx + 1 >= len(args):
            print("echo: missing file name after redirection")
            return

        filename = args[idx + 1]
        text = " ".join(expand(a) for a in args[:idx])
        try:
            with open(filename, mode, encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError as e:
            print(f"echo: {filename}: {e.strerror or e}")

    commands["echo"] = echo
