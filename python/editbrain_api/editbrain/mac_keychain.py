"""A service's key in the macOS login keychain, through the system's own `security`
command: the same entry (a generic password, its service and account) whether editbrain
keeps it or the person does from a terminal, so either reads what the other kept, and
nothing but macOS is needed.

`security` reads an entry it made itself without asking. One made by another program
(Keychain Access, an earlier tool) has macOS ask the person, once, whether `security` may
read it; a locked keychain has it ask for the login password."""

import subprocess

from .text import tr

SECURITY = "/usr/bin/security"
NOT_FOUND = 44  # errSecItemNotFound, as `security` exits


def get(service, account):
    """The key kept for `service` and `account`, or None."""
    r = subprocess.run([SECURITY, "find-generic-password", "-s", service, "-a", account, "-w"], capture_output=True, text=True)
    return r.stdout.rstrip("\n") or None if r.returncode == 0 else None


def put(service, account, key, label):
    """Keep `key` (replacing one kept before). It goes to `security` on its standard input,
    never in a command line another process could read. Raises if it can't be kept."""
    key = key.strip()
    if not key or any(c.isspace() or c in "\"'\\" for c in key):
        raise ValueError(tr("a key with spaces, quotes or a backslash in it can't be kept"))
    line = f'add-generic-password -U -s "{service}" -a "{account}" -l "{label}" -w "{key}"\n'
    r = subprocess.run([SECURITY, "-i"], input=line, capture_output=True, text=True)
    if r.returncode != 0 or get(service, account) != key:
        raise RuntimeError((r.stderr or r.stdout).strip() or tr("the keychain didn't keep it"))


def forget(service, account):
    """Take the key out; none kept is no error."""
    r = subprocess.run([SECURITY, "delete-generic-password", "-s", service, "-a", account], capture_output=True, text=True)
    if r.returncode not in (0, NOT_FOUND):
        raise RuntimeError(r.stderr.strip() or tr("security exited {code}", code=r.returncode))


def store_command(service, account, label):
    """The command a person runs to keep the key themselves: -w last and with no value, so
    `security` asks for it at its prompt and it is in no command line or history."""
    return f"security add-generic-password -U -s {service} -a {account} -l '{label}' -w"  # not text


def clear_command(service, account):
    return f"security delete-generic-password -s {service} -a {account}"  # not text
