author = "longtrinh2666"
version = "1.0.0"
description = "Extract zip archives"
permissions = ["native", "exec"]


import zipfile


def register(commands, ENV=None):
    def unzip(args):
        if not args:
            print("usage: unzip <zipfile> [destination]")
            return

        src = args[0]
        dest = args[1] if len(args) > 1 else "."
        try:
            with zipfile.ZipFile(src, "r") as zipf:
                names = zipf.namelist()
                zipf.extractall(dest)  # zipfile strips absolute paths and '..' components
            print(f"unzip: extracted {len(names)} entr{'y' if len(names) == 1 else 'ies'} to {dest}")
        except FileNotFoundError:
            print(f"unzip: {src}: No such file or directory")
        except zipfile.BadZipFile:
            print(f"unzip: {src}: not a valid zip archive")
        except OSError as e:
            print(f"unzip: {e.strerror or e}")

    commands["unzip"] = unzip
