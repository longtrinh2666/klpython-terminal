author = "longtrinh2666"
version = "1.0.0"
description = "Print the contents of a file (Windows-style alias of cat)"
permissions = ["native", "exec"]


import os


def register(commands, ENV=None):
    def type_cmd(args):
        if not args:
            print("usage: type <file>")
            return

        target = " ".join(args)
        path = os.path.abspath(target)
        if not os.path.exists(path):
            print(f"type: {target}: No such file or directory")
            return
        if os.path.isdir(path):
            print(f"type: {target}: Is a directory")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                data = f.read()
        except OSError as e:
            print(f"type: {target}: {e.strerror or e}")
            return
        if data:
            print(data, end="" if data.endswith("\n") else "\n")

    commands["type"] = type_cmd
