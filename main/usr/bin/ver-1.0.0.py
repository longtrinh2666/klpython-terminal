author = "longtrinh2666"
version = "1.0.0"
description = "Print the KLPython kernel version"
permissions = ["native", "exec"]


import platform


def register(commands, ENV):
    def ver(args):
        print(f"KLPython kernel {ENV['ver']} (Python {platform.python_version()}, {platform.system()})")

    commands["version"] = ver
    commands["ver"] = ver
