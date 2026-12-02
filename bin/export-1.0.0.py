author = "longtrinh2666"
version = "1.0.0"
description = "Set or list shell and environment variables"

import os
import re

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def register(commands, ENV=None):
    env = ENV if ENV is not None else {}

    def export(args):
        if not args:
            for key in sorted(env):
                print(f"{key}={env[key]}")
            return

        for item in args:
            if "=" not in item:
                print(f"export: '{item}': expected VAR=value")
                continue
            key, value = item.split("=", 1)
            if not _NAME.match(key):
                print(f"export: '{key}': not a valid identifier")
                continue
            os.environ[key] = value
            env[key] = value

    commands["export"] = export
