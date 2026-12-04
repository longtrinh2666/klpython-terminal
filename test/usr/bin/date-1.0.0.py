author = "longtrinh2666"
version = "1.0.0"
description = "Print the current date and time"
permissions = ["native", "exec"]


import datetime


def register(commands, ENV=None):
    def date(args):
        now = datetime.datetime.now().astimezone()
        print(now.strftime("%a %b %d %H:%M:%S %Y %z"))

    commands["date"] = date
    commands["time"] = date
