author = "longtrinh2666"
version = "1.0.0"
description = "Create tar archives (plain, gz, bz2, xz) and list their contents"
permissions = ["native", "exec"]


import os
import tarfile


def _mode(name):
    low = name.lower()
    if low.endswith((".tar.gz", ".tgz")):
        return "w:gz"
    if low.endswith((".tar.bz2", ".tbz2")):
        return "w:bz2"
    if low.endswith((".tar.xz", ".txz")):
        return "w:xz"
    return "w"


def register(commands, ENV=None):
    def tar(args):
        if len(args) < 2:
            print("usage: tar <tarfile> <path>...")
            print("       tar -f <tarfile> <folder>")
            print("       tar ls <tarfile>")
            return

        if args[0] == "ls":
            if len(args) != 2:
                print("usage: tar ls <tarfile>")
                return
            try:
                with tarfile.open(args[1], "r:*") as tarf:
                    for member in tarf.getmembers():
                        print(member.name)
            except FileNotFoundError:
                print(f"tar: {args[1]}: No such file or directory")
            except tarfile.ReadError:
                print(f"tar: {args[1]}: not a valid tar archive")
            return

        if args[0] == "-f":
            if len(args) != 3:
                print("usage: tar -f <tarfile> <folder>")
                return
            out, sources = args[1], [args[2]]
            if not os.path.isdir(args[2]):
                print(f"tar: {args[2]}: Not a directory")
                return
        else:
            out, sources = args[0], args[1:]

        missing = [s for s in sources if not os.path.exists(s)]
        if missing:
            for s in missing:
                print(f"tar: {s}: No such file or directory")
            return

        try:
            with tarfile.open(out, _mode(out)) as tarf:
                for src in sources:
                    tarf.add(src, arcname=os.path.basename(os.path.normpath(src)) if args[0] == "-f" else src)
            print(f"tar: wrote {out}")
        except OSError as e:
            print(f"tar: {out}: {e.strerror or e}")
        except tarfile.TarError as e:
            print(f"tar: {e}")

    commands["tar"] = tar
