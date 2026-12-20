"""Hardware collectors. Command output comes only from ``run_allowed``."""

from pathlib import Path

from pc_advisor.collect.board import read_board
from pc_advisor.collect.cpu import parse_lscpu
from pc_advisor.collect.gpu import parse_lspci
from pc_advisor.collect.memory import parse_meminfo
from pc_advisor.collect.storage import parse_lsblk
from pc_advisor.models import HardwareProfile
from pc_advisor.runner import run_allowed

MEMINFO_PATH = Path("/proc/meminfo")
DMI_DIR = Path("/sys/class/dmi/id")

__all__ = [
    "collect_profile",
    "parse_lsblk",
    "parse_lscpu",
    "parse_lspci",
    "parse_meminfo",
    "read_board",
]


def _read_meminfo() -> str | None:
    try:
        return MEMINFO_PATH.read_text()
    except OSError:
        return None


def collect_profile() -> HardwareProfile:
    """Collect a read-only hardware profile; unreadable parts go in ``missing``."""
    cpu = parse_lscpu(run_allowed("lscpu"))
    gpus = parse_lspci(run_allowed("lspci"))
    memory = parse_meminfo(_read_meminfo(), run_allowed("dmidecode_memory"))
    storage = parse_lsblk(run_allowed("lsblk"))
    board = read_board(DMI_DIR)
    missing: list[str] = []
    for prefix, obj in (("cpu", cpu), ("memory", memory), ("board", board)):
        for field, value in obj.model_dump().items():
            if value is None:
                missing.append(f"{prefix}.{field}")
    if not gpus:
        missing.append("gpus")
    if not storage:
        missing.append("storage")
    return HardwareProfile(
        cpu=cpu, gpus=gpus, memory=memory, storage=storage, board=board, missing=missing
    )
