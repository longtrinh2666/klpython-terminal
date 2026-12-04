author = "longtrinh2666"
version = "1.0.0"
description = "Clear the terminal screen"
permissions = ["native", "exec"]


import os


def register(commands, ENV=None):
    def clear(args):
        os.system("cls" if os.name == "nt" else "clear")

    commands["clear"] = clear
    commands["cls"] = clear
