author = "longtrinh2666"
version = "1.0.0"
description = "List directory contents"
permissions = ["native", "exec"]


import os
import time


def register(commands, ENV=None):
    def stamp(ts):
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))

    def ls(args):
        target = " ".join(args) if args else os.getcwd()
        path = os.path.abspath(target)

        if not os.path.exists(path):
            print(f"ls: cannot access '{target}': No such file or directory")
            return

        if os.path.isfile(path):
            st = os.stat(path)
            print(f"{stamp(st.st_mtime)}  {st.st_size:>12,}  {os.path.basename(path)}")
            return

        try:
            entries = list(os.scandir(path))
        except PermissionError:
            print(f"ls: cannot open directory '{target}': Permission denied")
            return
        except OSError as e:
            print(f"ls: {target}: {e.strerror or e}")
            return

        entries.sort(key=lambda e: (not e.is_dir(), e.name.lower()))
        print(f"Directory of {path}\n")

        files = dirs = total = 0
        for entry in entries:
            try:
                st = entry.stat()
            except OSError:
                print(f"{'?':<19}  {'?':>12}  {entry.name}")
                continue
            if entry.is_dir():
                dirs += 1
                print(f"{stamp(st.st_mtime)}  {'<DIR>':>12}  {entry.name}")
            else:
                files += 1
                total += st.st_size
                print(f"{stamp(st.st_mtime)}  {st.st_size:>12,}  {entry.name}")

        print(f"\n{files} file(s), {total:,} bytes")
        print(f"{dirs} dir(s)")

    commands["ls"] = ls
    commands["dir"] = ls
