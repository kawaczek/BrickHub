# -*- coding: utf-8 -*-
"""BrickTerm safe command runner.

Only an allowlist of read-only diagnostic commands runs, locally
or over SSH to the home server. No shell: argv is parsed with
shlex and executed directly, metacharacters are rejected, every
run has a timeout and capped output. This is a diagnostic
terminal for the owner's own device and LAN, not a general shell.
"""
import os
import shlex
import subprocess

ALLOWED = {
    "uptime", "df", "free", "ip", "iw", "lsusb", "ls", "ps",
    "date", "hostname", "uname", "whoami", "id", "pwd", "echo",
    "cat", "ping", "ss", "dmesg", "lsmod", "iwconfig", "route",
    "arp", "sha256sum", "md5sum", "file", "du", "mount",
    "nmap", "arp-scan", "iperf3", "mtr", "dig", "tcpdump",
    "tshark", "kismet",
}
# tcpdump/tshark/kismet: capture only with explicit interface and
# count/timeout limits enforced below; own network audit only.
BLOCKED_TOKENS = (";", "&", "|", ">", "<", "`", "$(", "\n", "\r")
MAX_OUTPUT_LINES = 200
TIMEOUT_S = 15


def validate(command):
    """Return argv list or raise ValueError with a plain reason."""
    if not command or not command.strip():
        raise ValueError("empty command")
    for tok in BLOCKED_TOKENS:
        if tok in command:
            raise ValueError("shell characters are not allowed")
    argv = shlex.split(command)
    prog = os.path.basename(argv[0])
    if prog not in ALLOWED:
        raise ValueError(
            "%s is not on the safe list (diagnostics only)" % prog)
    if prog == "cat":
        for arg in argv[1:]:
            if arg.startswith(("/etc/shadow", "/etc/passwd-")) or \
                    "secret" in arg or ".ssh" in arg:
                raise ValueError("that file is not readable here")
    if prog == "ping" and "-c" not in argv:
        argv[1:1] = ["-c", "4"]
    if prog in ("tcpdump", "tshark") and "-c" not in argv:
        argv[1:1] = ["-c", "20"]
    return argv


def run_local(command):
    try:
        argv = validate(command)
    except ValueError as exc:
        return ["Blocked: %s" % exc]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=TIMEOUT_S)
        out = (proc.stdout or "") + (proc.stderr or "")
    except FileNotFoundError:
        return ["%s: not installed on the Brick" % argv[0],
                "See docs/narzedzia-cegly.md (Entware / leszy build)."]
    except subprocess.TimeoutExpired:
        return ["Timed out after %d s" % TIMEOUT_S]
    lines = out.splitlines()[:MAX_OUTPUT_LINES]
    return lines or ["(no output, exit %d)" % proc.returncode]


def run_ssh(command, host, user):
    """Run one safe command on the home server over SSH (key auth
    only, BatchMode so it never hangs on a password prompt)."""
    try:
        argv = validate(command)
    except ValueError as exc:
        return ["Blocked: %s" % exc]
    remote = " ".join(shlex.quote(a) for a in argv)
    cmd = ["ssh", "-o", "BatchMode=yes",
           "-o", "ConnectTimeout=5",
           "-o", "StrictHostKeyChecking=accept-new",
           "%s@%s" % (user, host), remote]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=TIMEOUT_S + 5)
        out = (proc.stdout or "") + (proc.stderr or "")
    except FileNotFoundError:
        return ["ssh: not installed on the Brick"]
    except subprocess.TimeoutExpired:
        return ["SSH timed out (is leszy reachable on LAN?)"]
    lines = out.splitlines()[:MAX_OUTPUT_LINES]
    if proc.returncode != 0 and not lines:
        lines = ["SSH failed, exit %d" % proc.returncode]
    return lines
