"""Memory parser (/proc/meminfo text plus optional dmidecode -t memory text)."""

import re

from pc_advisor.models import MemoryInfo

_CHANNEL_RE = re.compile(r"CHANNEL[\s_-]*([A-Z])\b", re.IGNORECASE)


def _total_gb(meminfo: str | None) -> float | None:
    m = re.search(r"^MemTotal:\s+(\d+)\s*kB", meminfo or "", re.MULTILINE)
    return round(int(m.group(1)) / 1024 / 1024, 1) if m else None


def parse_meminfo(meminfo: str | None, dmidecode_text: str | None) -> MemoryInfo:
    """Combine total RAM with module count, speed and channels when available."""
    total = _total_gb(meminfo)
    if not dmidecode_text or not dmidecode_text.strip():
        return MemoryInfo(total_gb=total)
    modules = 0
    speeds: list[int] = []
    banks: set[str] = set()
    channels_known = True
    for block in dmidecode_text.split("\n\n"):
        if "Memory Device" not in block:
            continue
        size = re.search(r"^\s*Size:\s*(\d+)\s*(MB|GB)", block, re.MULTILINE)
        if not size:
            continue
        modules += 1
        speed = re.search(
            r"^\s*Configured (?:Memory|Clock) Speed:\s*(\d+)", block, re.MULTILINE
        ) or re.search(r"^\s*Speed:\s*(\d+)", block, re.MULTILINE)
        if speed:
            speeds.append(int(speed.group(1)))
        bank = re.search(r"^\s*Bank Locator:\s*(.+)$", block, re.MULTILINE)
        chan = _CHANNEL_RE.search(bank.group(1)) if bank else None
        if chan:
            banks.add(chan.group(1).upper())
        else:
            channels_known = False
    if modules == 0:
        return MemoryInfo(total_gb=total)
    return MemoryInfo(
        total_gb=total,
        modules=modules,
        speed_mhz=min(speeds) if speeds else None,
        channels=len(banks) if channels_known and banks else None,
    )
