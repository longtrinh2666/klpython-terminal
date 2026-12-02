author = "longtrinh2666"
version = "1.0.0"
description = "Print the current working directory"

import os


def register(commands, ENV=None):
    def pwd(args):
        print(os.getcwd())

    commands["pwd"] = pwd
