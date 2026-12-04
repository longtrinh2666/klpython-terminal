author = "longtrinh2666"
version = "1.0.0"
description = "Pause for a number of seconds, minutes or hours"
permissions = ["native", "exec"]


import math
import time


def register(commands, ENV=None):
    def sleep(args):
        if not args:
            print("usage: sleep <number>[s|m|h]")
            return

        raw = args[0].strip().lower()
        multiplier = 1.0
        if raw.endswith("m"):
            multiplier, raw = 60.0, raw[:-1]
        elif raw.endswith("h"):
            multiplier, raw = 3600.0, raw[:-1]
        elif raw.endswith("s"):
            raw = raw[:-1]

        try:
            seconds = float(raw) * multiplier
        except ValueError:
            print(f"sleep: invalid time interval '{args[0]}'")
            return

        if not math.isfinite(seconds) or seconds < 0:
            print(f"sleep: invalid time interval '{args[0]}'")
            return

        try:
            time.sleep(seconds)
        except KeyboardInterrupt:
            print()

    commands["sleep"] = sleep
