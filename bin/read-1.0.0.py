author = "longtrinh2666"
version = "1.0.0"
description = "Read a line of input into one or more variables"

import os


def register(commands, ENV=None):
    env = ENV if ENV is not None else {}

    def read(args):
        prompt = ""
        names = []
        i = 0
        while i < len(args):
            if args[i] == "-p" and i + 1 < len(args):
                prompt = args[i + 1]
                i += 2
            else:
                names.append(args[i])
                i += 1

        if not names:
            names = ["REPLY"]

        try:
            line = input(prompt)
        except (KeyboardInterrupt, EOFError):
            print()
            return

        # The last variable receives the remainder of the line.
        values = line.split(None, len(names) - 1)
        for idx, name in enumerate(names):
            value = values[idx] if idx < len(values) else ""
            env[name] = value
            os.environ[name] = value

    commands["read"] = read
