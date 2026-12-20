"""Read-only allowlisted command runner. Never uses a shell."""

import subprocess

ALLOWED_COMMANDS: dict[str, tuple[str, ...]] = {
    "lscpu": ("lscpu",),
    "lspci": ("lspci", "-mm"),
    "lsblk": ("lsblk", "-J", "-d", "-o", "NAME,SIZE,ROTA,TYPE,MODEL,RM"),
    "dmidecode_memory": ("dmidecode", "-t", "memory"),
}


MAX_OUTPUT_CHARS = 1_000_000
SAFE_ENV = {"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}


class CommandNotAllowed(Exception):
    """Raised when a command key is not in the allowlist."""


def run_allowed(key: str, timeout: float = 5.0) -> str | None:
    """Run the allowlisted command for ``key`` and return its stdout.

    Raises CommandNotAllowed for unknown keys. Returns None on a missing
    binary, timeout, OS error or non-zero exit code.
    Runs with a minimal fixed environment; stdout is capped at MAX_OUTPUT_CHARS.
    """
    if key not in ALLOWED_COMMANDS:
        raise CommandNotAllowed(key)
    argv = ALLOWED_COMMANDS[key]
    env = dict(SAFE_ENV)
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
            env=env,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout[:MAX_OUTPUT_CHARS]
