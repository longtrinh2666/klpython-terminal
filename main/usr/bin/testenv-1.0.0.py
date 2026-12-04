author = "longtrinh2666"
version = "1.0.0"
description = "Run test() from the optional 'env' module"
permissions = ["native", "exec"]



def register(commands, ENV=None):
    def testenv(args):
        try:
            import env
        except ImportError:
            print("testenv: module 'env' not found")
            return
        env.test()

    commands["testenv"] = testenv
