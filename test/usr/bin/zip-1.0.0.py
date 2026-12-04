author = "longtrinh2666"
version = "1.0.0"
description = "Create zip archives and list their contents"
permissions = ["native", "exec"]


import os
import zipfile


def _add(zipf, path):
    """Add a file or a whole directory tree to the archive. Returns the file count."""
    count = 0
    if os.path.isdir(path):
        base = os.path.dirname(os.path.abspath(path))
        for root, dirs, files in os.walk(path):
            rel_root = os.path.relpath(root, base)
            if not files and not dirs:
                zipf.write(root, rel_root + "/")
            for name in files:
                full = os.path.join(root, name)
                zipf.write(full, os.path.join(rel_root, name))
                count += 1
    else:
        zipf.write(path)
        count = 1
    return count


def register(commands, ENV=None):
    def zip_cmd(args):
        if len(args) < 2:
            print("usage: zip <zipfile> <path>...")
            print("       zip -f <zipfile> <folder>")
            print("       zip ls <zipfile>")
            return

        if args[0] == "ls":
            if len(args) != 2:
                print("usage: zip ls <zipfile>")
                return
            try:
                with zipfile.ZipFile(args[1], "r") as zipf:
                    for name in zipf.namelist():
                        print(name)
            except FileNotFoundError:
                print(f"zip: {args[1]}: No such file or directory")
            except zipfile.BadZipFile:
                print(f"zip: {args[1]}: not a valid zip archive")
            return

        if args[0] == "-f":
            if len(args) != 3:
                print("usage: zip -f <zipfile> <folder>")
                return
            out, folder = args[1], args[2]
            sources = [folder]
            if not os.path.isdir(folder):
                print(f"zip: {folder}: Not a directory")
                return
        else:
            out, sources = args[0], args[1:]

        if not out.lower().endswith(".zip"):
            out += ".zip"

        missing = [s for s in sources if not os.path.exists(s)]
        if missing:
            for s in missing:
                print(f"zip: {s}: No such file or directory")
            return

        try:
            total = 0
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipf:
                for src in sources:
                    total += _add(zipf, src)
            print(f"zip: added {total} file(s) to {out}")
        except OSError as e:
            print(f"zip: {out}: {e.strerror or e}")

    commands["zip"] = zip_cmd
