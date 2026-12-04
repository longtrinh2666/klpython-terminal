author = "longtrinh2666"
version = "1.0.0"
description = "Simple line-based text editor"
permissions = ["native", "exec"]


import os

HELP = ":up  :down  :edit <n>  :add  :del <n>  :save  :wq  :exit  :help"


def register(commands, ENV=None):
    def edit(args):
        if not args:
            print("usage: edit <file>")
            return
        edit_file(" ".join(args))

    commands["edit"] = edit


def edit_file(filename):
    lines = []
    if os.path.isdir(filename):
        print(f"edit: {filename}: Is a directory")
        return
    try:
        if os.path.exists(filename):
            with open(filename, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
    except OSError as e:
        print(f"edit: {filename}: {e.strerror or e}")
        return

    cursor = 0
    dirty = False

    def save():
        try:
            with open(filename, "w", encoding="utf-8") as f:
                f.writelines(lines)
        except OSError as e:
            print(f"edit: cannot write '{filename}': {e.strerror or e}")
            return False
        print(f"edit: wrote {len(lines)} line(s) to {filename}")
        return True

    while True:
        state = " [modified]" if dirty else ""
        print(f"\n--- {filename} ({len(lines)} lines){state} ---")
        if not lines:
            print("(empty file)")
        for i, line in enumerate(lines):
            marker = "->" if i == cursor else "  "
            print(f"{marker} {i + 1}: {line.rstrip()}")

        try:
            cmd = input("(edit) > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            cmd = ":exit"

        parts = cmd.split()
        op = parts[0] if parts else ""

        if op == ":up":
            cursor = max(0, cursor - 1)
        elif op == ":down":
            cursor = min(max(len(lines) - 1, 0), cursor + 1)
        elif op == ":edit":
            if len(parts) == 2 and parts[1].isdigit() and 1 <= int(parts[1]) <= len(lines):
                n = int(parts[1]) - 1
                try:
                    lines[n] = input(f"line {n + 1}: ") + "\n"
                    dirty = True
                    cursor = n
                except (EOFError, KeyboardInterrupt):
                    print()
            else:
                print("edit: usage: :edit <line number>")
        elif op == ":add":
            try:
                lines.append(input("new line: ") + "\n")
                dirty = True
                cursor = len(lines) - 1
            except (EOFError, KeyboardInterrupt):
                print()
        elif op == ":del":
            if len(parts) == 2 and parts[1].isdigit() and 1 <= int(parts[1]) <= len(lines):
                del lines[int(parts[1]) - 1]
                dirty = True
                cursor = min(cursor, max(len(lines) - 1, 0))
            else:
                print("edit: usage: :del <line number>")
        elif op == ":save":
            if save():
                dirty = False
        elif op == ":wq":
            if save():
                return
        elif op == ":exit":
            if dirty:
                try:
                    answer = input("edit: discard unsaved changes? [y/N] ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print()
                    answer = "y"
                if answer != "y":
                    continue
            print("edit: closed")
            return
        else:
            print(HELP)
