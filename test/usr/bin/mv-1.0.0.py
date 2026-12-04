author = "longtrinh2666"
version = "1.0.0"
description = "Move or rename files and directories"
permissions = ["native", "exec"]


import os
import shutil


def register(commands, ENV=None):
    def mv(args):
        rest = list(args)
        dirs_only = False
        if rest and rest[0] == "-r":
            dirs_only = True
            rest = rest[1:]

        if len(rest) != 2:
            print("usage: mv [-r] <old> <new>")
            print("  -r  source must be a directory")
            return

        old, new = rest
        if not os.path.exists(old):
            print(f"mv: cannot stat '{old}': No such file or directory")
            return
        if dirs_only and not os.path.isdir(old):
            print(f"mv: '{old}' is not a directory")
            return
        if os.path.exists(new) and not os.path.isdir(new):
            print(f"mv: cannot move to '{new}': File exists")
            return

        try:
            shutil.move(old, new)
        except shutil.Error as e:
            print(f"mv: {e}")
        except PermissionError:
            print("mv: Permission denied")
        except OSError as e:
            print(f"mv: {e.strerror or e}")

    commands["mv"] = mv
    commands["rename"] = mv
