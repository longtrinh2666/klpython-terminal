author = "longtrinh2666"
version = "1.0.0"
description = "Search for a text pattern in files"
permissions = ["native", "exec"]


import os


def register(commands, ENV=None):
    def grep(args):
        rest = list(args)
        ignore_case = False
        if rest and rest[0] == "-i":
            ignore_case = True
            rest = rest[1:]

        if len(rest) < 2:
            print("usage: grep [-i] <pattern> <file>...")
            return

        pattern = rest[0].lower() if ignore_case else rest[0]
        files = rest[1:]
        show_name = len(files) > 1
        total = 0

        for target in files:
            path = os.path.abspath(target)
            if not os.path.exists(path):
                print(f"grep: {target}: No such file or directory")
                continue
            if os.path.isdir(path):
                print(f"grep: {target}: Is a directory")
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for num, line in enumerate(f, 1):
                        hay = line.lower() if ignore_case else line
                        if pattern in hay:
                            prefix = f"{target}:" if show_name else ""
                            print(f"{prefix}{num}: {line.rstrip()}")
                            total += 1
            except OSError as e:
                print(f"grep: {target}: {e.strerror or e}")

        if total == 0:
            print(f"grep: no match for '{rest[0]}'")

    commands["grep"] = grep
