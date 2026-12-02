author = "longtrinh2666"
version = "1.0.0"
description = "Change the working directory, or print it when no path is given"

import os


def register(commands, ENV=None):
    def cd(args):
        if not args:
            print(os.getcwd())
            return

        # Unquoted paths with spaces arrive as several arguments, so join them.
        target = " ".join(args)
        try:
            os.chdir(os.path.expanduser(target))
        except FileNotFoundError:
            print(f"cd: {target}: No such file or directory")
        except NotADirectoryError:
            print(f"cd: {target}: Not a directory")
        except PermissionError:
            print(f"cd: {target}: Permission denied")
        except OSError as e:
            print(f"cd: {target}: {e.strerror or e}")

    commands["cd"] = cd
