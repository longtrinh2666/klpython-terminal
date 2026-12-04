author = "longtrinh2666"
version = "1.0.0"
description = "Create directories"
permissions = ["native", "exec"]


import os


def register(commands, ENV=None):
    def mkdir(args):
        rest = list(args)
        parents = False
        if rest and rest[0] == "-p":
            parents = True
            rest = rest[1:]

        if not rest:
            print("usage: mkdir [-p] <dir>...")
            return

        for name in rest:
            try:
                if parents:
                    os.makedirs(name, exist_ok=True)
                else:
                    os.mkdir(name)
            except FileExistsError:
                print(f"mkdir: cannot create directory '{name}': File exists")
            except FileNotFoundError:
                print(f"mkdir: cannot create directory '{name}': No such file or directory (use -p)")
            except PermissionError:
                print(f"mkdir: cannot create directory '{name}': Permission denied")
            except OSError as e:
                print(f"mkdir: cannot create directory '{name}': {e.strerror or e}")

    commands["mkdir"] = mkdir
