author = "longtrinh2666"
version = "1.0.0"
description = "Remove files and directory trees"
permissions = ["native", "exec"]


import os
import shutil


def _confirm(question):
    try:
        return input(f"{question} [y/N] ").strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def register(commands, ENV=None):
    def rm(args):
        rest = list(args)
        letters = set()
        while rest and rest[0].startswith("-") and len(rest[0]) > 1:
            letters.update(rest.pop(0)[1:])

        bad = letters - set("rRf")
        if bad:
            print(f"rm: invalid option -- '{sorted(bad)[0]}'")
            return
        recursive = bool(letters & set("rR"))
        force = "f" in letters

        if not rest:
            print("usage: rm [-r|-f] <path>...")
            print("  -r  remove directories (asks for confirmation)")
            print("  -f  remove without asking, directories included")
            return

        for target in rest:
            path = os.path.abspath(target)

            if os.path.dirname(path) == path:
                print(f"rm: refusing to remove '{path}'")
                continue
            if not os.path.lexists(path):
                if not force:
                    print(f"rm: cannot remove '{target}': No such file or directory")
                continue

            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    if not (recursive or force):
                        print(f"rm: cannot remove '{target}': Is a directory (use -r or -f)")
                        continue
                    if not force and not _confirm(f"rm: remove directory '{target}' and everything in it?"):
                        print("rm: cancelled")
                        continue
                    shutil.rmtree(path)
                else:
                    if not force and not _confirm(f"rm: remove file '{target}'?"):
                        print("rm: cancelled")
                        continue
                    os.remove(path)
            except PermissionError:
                print(f"rm: cannot remove '{target}': Permission denied")
            except OSError as e:
                print(f"rm: cannot remove '{target}': {e.strerror or e}")

    commands["rm"] = rm
