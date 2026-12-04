author = "longtrinh2666"
version = "1.0.0"
description = "List the commands available in this shell"
permissions = ["native", "exec"]


import textwrap

WIDTH = 76      # inner width of the box
USAGE_COL = 28  # width of the usage column

# (command names that must be registered, usage, description)
ENTRIES = [
    (("cd",), "cd [path]", "Change directory, or print the current one."),
    (("ls", "dir"), "ls | dir [path]", "List directory contents."),
    (("pwd",), "pwd", "Print the working directory."),
    (("mkdir",), "mkdir [-p] <dir>...", "Create directories."),
    (("mkfile",), "mkfile <file>...", "Create empty files."),
    (("rm",), "rm [-r|-f] <path>", "Remove a file or directory tree. -r asks first, -f does not."),
    (("copy", "cp"), "copy [-f] <src> <dst>", "Copy a file. With -f, copy a directory tree."),
    (("mv", "rename"), "mv | rename <old> <new>", "Move or rename a file or folder."),
    (("cat",), "cat <file>...", "Print file contents."),
    (("type",), "type <file>", "Print file contents."),
    (("grep",), "grep [-i] <pat> <file>...", "Search for text in files."),
    (("find",), "find [-i] <name> [path]", "Search file and folder names."),
    (("edit",), "edit <file>", "Line editor. Type :help inside for commands."),
    (("echo",), "echo <text> [> | >> file]", "Print text, or write it to a file."),
    (("export",), "export [VAR=value]", "Set a variable, or list all variables."),
    (("read",), "read [-p text] [var...]", "Read a line of input into variables."),
    (("sleep",), "sleep <n>[s|m|h]", "Pause for the given time."),
    (("date", "time"), "date | time", "Print the current date and time."),
    (("ver", "version"), "ver | version", "Print the kernel version."),
    (("lscpu",), "lscpu [-f]", "Show CPU information. -f also prints flags."),
    (("python",), "python", "Open an interactive Python console."),
    (("run", "bash", "./"), "run <file>", "Run a .py .sh .bat .exe .com or .kl file."),
    (("if",), "if <cond> [elif|else]", "Conditional block (inside .kl scripts)."),
    (("while",), "while <cond>", "Loop block (inside .kl scripts)."),
    (("zip",), "zip <zip> <files...>", "Create a zip archive."),
    (("zip",), "zip -f <zip> <folder>", "Zip a whole folder."),
    (("zip",), "zip ls <zip>", "List the contents of a zip archive."),
    (("unzip",), "unzip <zip> [dst]", "Extract a zip archive."),
    (("tar",), "tar <tar> <files...>", "Create a tar archive (.tar .tar.gz .tar.bz2 .tar.xz)."),
    (("tar",), "tar -f <tar> <folder>", "Archive a whole folder."),
    (("tar",), "tar ls <tar>", "List the contents of a tar archive."),
    (("untar",), "untar <tar> [dst]", "Extract a tar archive."),
    (("nwm",), "nwm [command]", "Network manager. Run one command, or open its shell."),
    (("whoami",), "whoami", "Print the current user name."),
    (("id",), "id", "Show uid, sudo rights and home folder."),
    (("passwd",), "passwd [-d] [user]", "Change a password. Root: any user; -d removes it."),
    (("su",), "su [user]", "Switch user (default root). 'exit' goes back."),
    (("sudo",), "sudo [-k][-u user] <cmd>", "Run a command as root (or another user)."),
    (("adduser",), "adduser [--sudo] <name>", "Create a user (root only)."),
    (("deluser",), "deluser [--remove-home] <n>", "Delete a user (root only)."),
    (("sudoers",), "sudoers [add|rm|list] [u]", "Choose who may use sudo (root only)."),
    (("clear", "cls"), "clear | cls", "Clear the screen."),
    (("exit",), "exit [status]", "Quit the shell."),
]

# Built into the kernel, always available.
BUILTIN = [
    ("bin <command>", "Package manager. Run 'bin' for its own usage."),
]


def _rows(usage, desc):
    lines = textwrap.wrap(desc, WIDTH - USAGE_COL - 2) or [""]
    out = []
    for i, text in enumerate(lines):
        left = usage if i == 0 else ""
        out.append("| " + left.ljust(USAGE_COL) + text.ljust(WIDTH - USAGE_COL - 2) + " |")
    return out


def register(commands, ENV=None):
    def help_cmd(args):
        available = [(u, d) for names, u, d in ENTRIES if any(n in commands for n in names)]
        available += BUILTIN

        if args:
            key = args[0].lower()
            found = [(u, d) for u, d in available if key in u.lower().split()[0].split("|")
                     or key in u.lower().replace("|", " ").split()]
            if not found:
                print(f"help: no help entry for '{args[0]}'")
                return
            for u, d in found:
                print(f"{u:<{USAGE_COL}}{d}")
            return

        print(" " + "_" * (WIDTH + 1))
        print("|" + " Command List ".center(WIDTH, "_") + "|")
        for usage, desc in available:
            for row in _rows(usage, desc):
                print(row)
        print("|" + "_" * WIDTH + "|")
        print(f"{len(available)} entries. Use 'help <command>' for a single entry.")

    commands["help"] = help_cmd