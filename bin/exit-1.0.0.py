author = "longtrinh2666"
version = "1.0.0"
description = "Exit the shell"

import sys


def register(commands, ENV=None):
    def exit_cmd(args):
        status = 0
        if args:
            try:
                status = int(args[0])
            except ValueError:
                print(f"exit: {args[0]}: numeric argument required")
                return
        print("exit")
        sys.exit(status)

    commands["exit"] = exit_cmd
