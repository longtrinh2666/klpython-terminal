author = "longtrinh2666"
version = "1.0.0"
description = "HTTP client utility"
permissions = ["native", "exec"]


import urllib.request
import urllib.error


def register(commands, ENV):

    def curl(args):
        if not args:
            print("Usage: curl [-o FILE] URL")
            return

        output = None

        if args[0] == "-o":
            if len(args) < 3:
                print("Usage: curl -o FILE URL")
                return
            output = args[1]
            url = args[2]
        else:
            url = args[-1]

        if not url.startswith(("http://", "https://")):
            print("curl: Invalid URL")
            return

        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "KLPython/1.0"}
            )

            with urllib.request.urlopen(request, timeout=30) as response:
                if output:
                    with open(output, "wb") as f:
                        while True:
                            chunk = response.read(8192)
                            if not chunk:
                                break
                            f.write(chunk)
                    print(f"Saved: {output}")
                else:
                    print(response.read(1024 * 1024).decode(
                        "utf-8", errors="replace"
                    ))

        except urllib.error.HTTPError as e:
            print(f"curl: HTTP error {e.code}")
        except urllib.error.URLError as e:
            print(f"curl: Network error: {e.reason}")
        except OSError as e:
            print(f"curl: {e}")

    commands["curl"] = curl
