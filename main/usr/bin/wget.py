author = "longtrinh2666"
version = "1.0.0"
description = "HTTP file downloader"
permissions = ["native", "exec"]


import os
import urllib.request
import urllib.error
from urllib.parse import urlparse, unquote


def register(commands, ENV):

    def wget(args):
        if not args:
            print("Usage: wget [-O FILE] URL")
            return

        if args[0] == "-O":
            if len(args) < 3:
                print("Usage: wget -O FILE URL")
                return
            output = args[1]
            url = args[2]
        else:
            url = args[-1]
            output = os.path.basename(unquote(urlparse(url).path))

            if not output:
                output = "index.html"

        if not url.startswith(("http://", "https://")):
            print("wget: Invalid URL")
            return

        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "KLPython/1.0"}
            )

            with urllib.request.urlopen(request, timeout=30) as response:
                with open(output, "wb") as f:
                    while True:
                        chunk = response.read(8192)
                        if not chunk:
                            break
                        f.write(chunk)

            print(f"Downloaded: {output}")

        except urllib.error.HTTPError as e:
            print(f"wget: HTTP error {e.code}")
        except urllib.error.URLError as e:
            print(f"wget: Network error: {e.reason}")
        except OSError as e:
            print(f"wget: {e}")

    commands["wget"] = wget
