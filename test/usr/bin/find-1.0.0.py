author = "longtrinh2666"
version = "1.0.0"
description = "Search file and folder names below a directory"
permissions = ["native", "exec"]


import os


def register(commands, ENV=None):
    def find(args):
        rest = list(args)
        ignore_case = False
        if rest and rest[0] == "-i":
            ignore_case = True
            rest = rest[1:]

        if not rest:
            print("usage: find [-i] <name> [path]")
            return

        needle = rest[0].lower() if ignore_case else rest[0]
        start = rest[1] if len(rest) > 1 else os.getcwd()
        if not os.path.isdir(start):
            print(f"find: '{start}': No such directory")
            return

        matches = []
        for root, dirs, files in os.walk(start):
            for name in dirs + files:
                hay = name.lower() if ignore_case else name
                if needle in hay:
                    matches.append(os.path.relpath(os.path.join(root, name), start))

        if not matches:
            print(f"find: no match for '{rest[0]}'")
            return
        for m in sorted(matches):
            print(m)
        print(f"{len(matches)} match(es)")

    commands["find"] = find
