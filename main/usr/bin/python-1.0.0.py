author = "longtrinh2666"
version = "1.0.0"
description = "Open an interactive Python console"
permissions = ["native", "exec"]


import code


def register(commands, ENV=None):
    def python(args):
        namespace = {"commands": commands, "ENV": ENV}
        banner = "KLPython interactive console (exit() or Ctrl+D to return to the shell)"
        try:
            code.interact(banner=banner, local=namespace, exitmsg="")
        except SystemExit:
            # exit() inside the console must not terminate the whole shell
            pass

    commands["python"] = python
