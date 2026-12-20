"""GPU parser (lspci -mm output)."""

import re
import shlex

from pc_advisor.models import GpuInfo

_VGA_CLASSES = ("VGA compatible controller", "3D controller", "Display controller")


def _vendor(name: str) -> str:
    low = name.lower()
    if "nvidia" in low:
        return "NVIDIA"
    if "intel" in low:
        return "Intel"
    if "advanced micro devices" in low or re.search(r"\b(amd|ati)\b", low):
        return "AMD"
    return name


def _model(name: str) -> str:
    # "Navi 23 [Radeon RX 6600/6600 XT/6600M]" -> "Radeon RX 6600"
    if "[" in name and name.rstrip().endswith("]"):
        inner = name[name.index("[") + 1 : name.rindex("]")]
        return inner.split("/")[0].strip()
    return name


def parse_lspci(text: str | None) -> list[GpuInfo]:
    """Return the display adapters found in ``lspci -mm`` output."""
    gpus: list[GpuInfo] = []
    for line in (text or "").splitlines():
        try:
            parts = shlex.split(line)
        except ValueError:
            continue
        if len(parts) < 4 or parts[1] not in _VGA_CLASSES:
            continue
        gpus.append(
            GpuInfo(vendor=_vendor(parts[2]), model=_model(parts[3]), raw_model=parts[3].strip())
        )
    return gpus
