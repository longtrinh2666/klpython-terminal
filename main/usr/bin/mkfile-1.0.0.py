author = "longtrinh2666"
version = "1.0.0"
description = "Create empty files"
permissions = ["native", "exec"]


import os


def register(commands, ENV=None):
    def mkfile(args):
        if not args:
            print("usage: mkfile <file>...")
            return

        for name in args:
            path = os.path.abspath(name)
            if os.path.exists(path):
                print(f"mkfile: cannot create '{name}': File exists")
                continue
            try:
                with open(path, "x", encoding="utf-8"):
                    pass
            except FileNotFoundError:
                print(f"mkfile: cannot create '{name}': No such file or directory")
            except OSError as e:
                print(f"mkfile: cannot create '{name}': {e.strerror or e}")

    commands["mkfile"] = mkfile
