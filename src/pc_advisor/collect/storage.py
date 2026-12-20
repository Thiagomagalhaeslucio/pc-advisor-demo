"""Storage parser (lsblk -J output)."""

import json

from pc_advisor.models import StorageInfo

_VIRTUAL_PREFIXES = ("zram", "loop", "ram")
_UNITS = {"K": 1 / 1024 / 1024, "M": 1 / 1024, "G": 1.0, "T": 1024.0, "P": 1024.0 * 1024}


def _size_gb(size: str) -> float | None:
    size = size.strip().replace(",", ".")
    if not size or size[-1].upper() not in _UNITS:
        return None
    try:
        return round(float(size[:-1]) * _UNITS[size[-1].upper()], 1)
    except ValueError:
        return None


def parse_lsblk(text: str | None) -> list[StorageInfo]:
    """Return physical disks (type ``disk``) from ``lsblk -J`` output."""
    try:
        data = json.loads(text or "")
        devices = data["blockdevices"]
    except (ValueError, KeyError, TypeError):
        return []
    disks: list[StorageInfo] = []
    for dev in devices if isinstance(devices, list) else []:
        if not isinstance(dev, dict) or dev.get("type") != "disk":
            continue
        name = str(dev.get("name") or "")
        if name.startswith(_VIRTUAL_PREFIXES) or dev.get("rm") is True or str(dev.get("rm")) == "1":
            continue
        size = _size_gb(str(dev.get("size") or ""))
        if size is None:
            continue
        rota = dev.get("rota")
        rotational = rota is True or str(rota) in ("1", "true")
        kind = "nvme" if name.startswith("nvme") else "hdd" if rotational else "ssd"
        model = dev.get("model")
        disks.append(
            StorageInfo(model=str(model).strip() if model else None, size_gb=size, kind=kind)
        )
    return disks
