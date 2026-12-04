author = "longtrinh2666"
version = "1.0.0"
description = "Network manager: interfaces, Wi-Fi, ping, speed test, public IP (direct or interactive)"
permissions = ["native", "exec"]


import os
import platform
import re
import shlex
import socket
import subprocess
import tempfile
from xml.sax.saxutils import escape

HELP = """usage: nwm [command]   (no command opens the interactive nwm shell)

nwm commands:
  ipconfig | ifconfig                  show network interfaces and addresses
  wifi scan                            list visible Wi-Fi networks
  wifi connect <SSID> [password]       connect to a Wi-Fi network
  wifi disconnect                      disconnect from Wi-Fi
  ping <host>                          send 4 echo requests
  speedtest                            measure download, upload and latency
  publicip                             show the public IP address
  help                                 show this list
  exit                                 leave network manager"""

_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


def _split(line):
    posix = os.name != "nt"
    parts = shlex.split(line, posix=posix)
    if not posix:
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def _run(cmd, capture=False):
    """Run an external tool. Returns the CompletedProcess, or None if it is missing."""
    try:
        return subprocess.run(cmd, capture_output=capture, text=capture, check=False)
    except FileNotFoundError:
        print(f"nwm: {cmd[0]}: command not found")
        return None


def show_interfaces():
    try:
        import psutil
    except ImportError:
        print("nwm: python module 'psutil' is not installed")
        return

    hostname = socket.gethostname()
    try:
        address = socket.gethostbyname(hostname)
    except OSError:
        address = "unknown"
    print(f"Hostname : {hostname}")
    print(f"Address  : {address}")

    for name, addrs in psutil.net_if_addrs().items():
        print(f"\n{name}")
        for addr in addrs:
            if addr.family == socket.AF_INET:
                print(f"  inet   {addr.address}")
            elif addr.family == socket.AF_INET6:
                print(f"  inet6  {addr.address}")
            elif addr.family == psutil.AF_LINK:
                print(f"  ether  {addr.address}")


def wifi_scan():
    system = platform.system()
    if system == "Windows":
        r = _run(["netsh", "wlan", "show", "networks"], capture=True)
        if r:
            print(r.stdout.strip() or r.stderr.strip())
    elif system == "Linux":
        r = _run(["nmcli", "-t", "-f", "SSID,SIGNAL", "dev", "wifi"], capture=True)
        if not r:
            return
        if r.returncode != 0:
            print(f"nwm: nmcli: {r.stderr.strip() or 'scan failed'}")
            return
        print(f"{'SIGNAL':<8}SSID")
        for line in r.stdout.splitlines():
            if ":" not in line:
                continue
            ssid, signal = line.rsplit(":", 1)
            print(f"{signal:<8}{ssid.replace(chr(92) + ':', ':') or '<hidden>'}")
    elif system == "Darwin":
        airport = "/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport"
        r = _run([airport, "-s"], capture=True)
        if r:
            print(r.stdout.strip() or r.stderr.strip())
    else:
        print("nwm: unsupported operating system")


def wifi_connect(ssid, password=None):
    system = platform.system()
    if system == "Windows":
        if password:
            xml = (
                '<?xml version="1.0"?>\n'
                '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">\n'
                f"  <name>{escape(ssid)}</name>\n"
                f"  <SSIDConfig><SSID><name>{escape(ssid)}</name></SSID></SSIDConfig>\n"
                "  <connectionType>ESS</connectionType>\n"
                "  <connectionMode>auto</connectionMode>\n"
                "  <MSM><security>\n"
                "    <authEncryption><authentication>WPA2PSK</authentication>"
                "<encryption>AES</encryption><useOneX>false</useOneX></authEncryption>\n"
                "    <sharedKey><keyType>passPhrase</keyType><protected>false</protected>"
                f"<keyMaterial>{escape(password)}</keyMaterial></sharedKey>\n"
                "  </security></MSM>\n"
                "</WLANProfile>\n"
            )
            # The profile holds the password in clear text: use a temp file and delete it.
            fd, tmp = tempfile.mkstemp(suffix=".xml")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(xml)
                _run(["netsh", "wlan", "add", "profile", f"filename={tmp}", "user=all"])
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        _run(["netsh", "wlan", "connect", f"name={ssid}"])
    elif system == "Linux":
        cmd = ["nmcli", "d", "wifi", "connect", ssid]
        if password:
            cmd += ["password", password]
        _run(cmd)
    elif system == "Darwin":
        cmd = ["networksetup", "-setairportnetwork", "Wi-Fi", ssid]
        if password:
            cmd.append(password)
        _run(cmd)
    else:
        print("nwm: unsupported operating system")


def wifi_disconnect():
    system = platform.system()
    if system == "Windows":
        _run(["netsh", "wlan", "disconnect"])
    elif system == "Linux":
        r = _run(["nmcli", "-t", "-f", "DEVICE,TYPE", "device"], capture=True)
        if not r:
            return
        device = None
        for line in r.stdout.splitlines():
            dev, _, kind = line.partition(":")
            if kind == "wifi":
                device = dev
                break
        if device is None:
            print("nwm: no Wi-Fi device found")
            return
        _run(["nmcli", "device", "disconnect", device])
    elif system == "Darwin":
        _run(["networksetup", "-setairportpower", "Wi-Fi", "off"])
    else:
        print("nwm: unsupported operating system")


def ping(host):
    if not _HOST.match(host):
        print(f"nwm: invalid host '{host}'")
        return
    flag = "-n" if platform.system() == "Windows" else "-c"
    _run(["ping", flag, "4", host])


def speed_test():
    try:
        import speedtest
    except ImportError:
        print("nwm: python module 'speedtest-cli' is not installed")
        return
    try:
        st = speedtest.Speedtest()
        print("Selecting best server...")
        st.get_best_server()
        print(f"Download : {round(st.download() / 1e6, 2)} Mbit/s")
        print(f"Upload   : {round(st.upload() / 1e6, 2)} Mbit/s")
        print(f"Latency  : {st.results.ping} ms")
    except Exception as e:
        print(f"nwm: speedtest failed: {e}")


def public_ip():
    try:
        import requests
    except ImportError:
        print("nwm: python module 'requests' is not installed")
        return
    try:
        print(requests.get("https://api.ipify.org", timeout=8).text)
    except Exception as e:
        print(f"nwm: cannot fetch public IP: {e}")


def dispatch(parts):
    """Run one nwm command. Returns False when the command asks to leave the shell."""
    cmd, rest = parts[0].lower(), parts[1:]

    if cmd in ("ipconfig", "ifconfig"):
        show_interfaces()
    elif cmd == "wifi":
        sub = rest[0].lower() if rest else ""
        if sub == "scan":
            wifi_scan()
        elif sub == "connect" and len(rest) >= 2:
            wifi_connect(rest[1], rest[2] if len(rest) > 2 else None)
        elif sub == "disconnect":
            wifi_disconnect()
        else:
            print("usage: wifi scan | wifi connect <SSID> [password] | wifi disconnect")
    elif cmd == "ping":
        if rest:
            ping(rest[0])
        else:
            print("usage: ping <host>")
    elif cmd == "speedtest":
        speed_test()
    elif cmd == "publicip":
        public_ip()
    elif cmd == "help":
        print(HELP)
    elif cmd == "exit":
        return False
    else:
        print(f"nwm: {cmd}: unknown command (type 'nwm help')")
    return True


def register(commands, ENV=None):
    def nwm(args):
        # Direct mode: "nwm ipconfig", "nwm wifi scan", "nwm ping example.com", ...
        if args:
            dispatch(args)
            return

        # Interactive mode: plain "nwm"
        print("nwm: network manager ('help' for commands, 'exit' to quit)")
        while True:
            try:
                line = input("nwm> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            try:
                parts = _split(line)
            except ValueError as e:
                print(f"nwm: syntax error: {e}")
                continue
            if not parts:
                continue
            if not dispatch(parts):
                break

    commands["nwm"] = nwm
