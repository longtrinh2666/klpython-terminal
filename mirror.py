"""Generate the KLPython mirror index. Run it from the mirror branch root after
adding, removing or editing packages in bin/.

It writes:
  mirror.json          mirror entry point (name, download base URL, kernel -> manifest)
  mirror/<VER>.json    the list of packages for that kernel version

There are no checksums: trust is decided when a package is installed, and the
kernel confines every package to its jail, so nothing here has to be re-signed
when a package changes.
"""
import ast
import json
import os
import re

VER = "1.3.0"  # kernel version this index is for
NAME = "KLpython-official-mirror"
RAW = "https://raw.githubusercontent.com/longtrinh2666/klpython-terminal/refs/heads/mirror"

# Commands the kernel provides itself: a package with these names would be ignored.
BUILTINS = {"cd", "pwd", "export", "read", "exit", "run", "bash", "if", "while", "bin",
            "su", "sudo", "passwd", "adduser", "deluser", "sudoers", "whoami", "id"}

# Same rule the kernel applies to names it receives from a mirror.
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.py$")
WIN_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


def stem(fname):
    s = re.sub(r"-\d+(?:\.\d+)*\.py$", "", fname)
    return s if s != fname else fname[:-3]


def problem(path, fname):
    """Why a file must not be published, or None."""
    if not NAME_RE.match(fname) or ".." in fname or fname.split(".")[0].lower() in WIN_RESERVED:
        return "name not allowed by the kernel (letters, digits, '.', '_', '-' only)"
    if stem(fname) in BUILTINS:
        return "same name as a kernel builtin, the kernel would ignore it"
    try:
        with open(path, "r", encoding="utf-8") as f:
            ast.parse(f.read())
    except (SyntaxError, UnicodeDecodeError) as e:
        return f"not valid Python ({e})"
    return None


def main():
    base = os.path.dirname(os.path.abspath(__file__))
    bin_dir = os.path.join(base, "bin")
    if not os.path.isdir(bin_dir):
        os.makedirs(bin_dir)
        print("Created bin/. Put the package .py files in it and run this script again.")
        return

    packs = []
    for fname in sorted(os.listdir(bin_dir)):
        if not fname.endswith(".py"):
            continue
        why = problem(os.path.join(bin_dir, fname), fname)
        if why:
            print(f"  skipped {fname}: {why}")
        else:
            packs.append(fname)

    os.makedirs(os.path.join(base, "mirror"), exist_ok=True)
    with open(os.path.join(base, "mirror", f"{VER}.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"ver": VER, "pack": packs}, f, indent=4)
        f.write("\n")
    with open(os.path.join(base, "mirror.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"name": NAME, "pack-url": f"{RAW}/bin/",
                   "kernel": {VER: f"{RAW}/mirror/{VER}.json"}}, f, indent=4)
        f.write("\n")

    print(f"mirror.json and mirror/{VER}.json written, {len(packs)} packages")


if __name__ == "__main__":
    main()
