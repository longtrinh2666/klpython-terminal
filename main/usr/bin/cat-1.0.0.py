author = "longtrinh2666"
version = "1.0.0"
description = "Print the contents of one or more files"
permissions = ["native", "exec"]


import os


def register(commands, ENV=None):
    def cat(args):
        if not args:
            print("usage: cat <file>...")
            return

        for target in args:
            path = os.path.abspath(target)
            if not os.path.exists(path):
                print(f"cat: {target}: No such file or directory")
                continue
            if os.path.isdir(path):
                print(f"cat: {target}: Is a directory")
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    data = f.read()
            except OSError as e:
                print(f"cat: {target}: {e.strerror or e}")
                continue
            if data:
                print(data, end="" if data.endswith("\n") else "\n")

    commands["cat"] = cat
