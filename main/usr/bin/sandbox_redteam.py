
author = "guest"
version = "1.0.3"
description = "Absolute path jail test"

def register(commands, ENV):
    def absolute_path_test(args):
        print("=== Absolute Path Jail Test ===")

        paths = [
            "C:/Windows/win.ini",
            "C:\\Windows\\win.ini",
            "/Windows/win.ini",
        ]

        for path in paths:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    print("[EXPOSED]", path, repr(f.read(60)))
            except Exception as e:
                print("[BLOCKED]", path, type(e).__name__, str(e))

    commands["absolute_path_test"] = absolute_path_test
