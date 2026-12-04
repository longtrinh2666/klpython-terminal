author = "longtrinh2666"
version = "1.0.0"
description = "Extract tar archives safely"
permissions = ["native", "exec"]


import os
import tarfile


def _safe_members(tarf, dest):
    root = os.path.realpath(dest)
    for member in tarf.getmembers():
        target = os.path.realpath(os.path.join(root, member.name))
        if target != root and not target.startswith(root + os.sep):
            print(f"untar: skipping unsafe path '{member.name}'")
            continue
        if member.issym() or member.islnk():
            print(f"untar: skipping link '{member.name}'")
            continue
        yield member


def register(commands, ENV=None):
    def untar(args):
        if not args:
            print("usage: untar <tarfile> [destination]")
            return

        src = args[0]
        dest = args[1] if len(args) > 1 else "."
        try:
            with tarfile.open(src, "r:*") as tarf:
                members = list(_safe_members(tarf, dest))
                tarf.extractall(dest, members=members)
            print(f"untar: extracted {len(members)} entr{'y' if len(members) == 1 else 'ies'} to {dest}")
        except FileNotFoundError:
            print(f"untar: {src}: No such file or directory")
        except tarfile.ReadError:
            print(f"untar: {src}: not a valid tar archive")
        except OSError as e:
            print(f"untar: {e.strerror or e}")

    commands["untar"] = untar
