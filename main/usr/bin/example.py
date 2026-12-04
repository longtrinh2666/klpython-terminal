author = "guest"
version = "1.0.0"
description = "Demo package that runs inside the sandbox"
permissions = ["native", "exec"]


# This package has no imports and touches no files, so it can run in the
# restricted sandbox. Use it as a template for unverified packages.


def register(commands, ENV):
    def hello(args):
        print("hello: sandboxed package is working")

    commands["hello"] = hello
