author = "longtrinh2666"
version = "1.0.0"
description = "Copy files, or directory trees with -f"
permissions = ["native", "exec"]


import os
import shutil


def register(commands, ENV=None):
    def copy(args):
        rest = list(args)
        tree = False
        if rest and rest[0] in ("-f", "-r", "-R"):
            tree = True
            rest = rest[1:]

        if len(rest) != 2:
            print("usage: copy [-f] <src> <dst>")
            return

        src, dst = rest
        if not os.path.exists(src):
            print(f"copy: cannot stat '{src}': No such file or directory")
            return

        try:
            if os.path.isdir(src):
                if not tree:
                    print(f"copy: '{src}' is a directory (use -f to copy a directory tree)")
                    return
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
        except FileExistsError:
            print(f"copy: cannot copy to '{dst}': File exists")
        except shutil.SameFileError:
            print(f"copy: '{src}' and '{dst}' are the same file")
        except PermissionError:
            print("copy: Permission denied")
        except OSError as e:
            print(f"copy: {e.strerror or e}")

    commands["copy"] = copy
    commands["cp"] = copy
