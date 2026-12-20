"""Motherboard reader. Only board_vendor and board_name are ever read."""

from pathlib import Path

from pc_advisor.models import BoardInfo

_SOCKETS = {
    "B450": "AM4",
    "B550": "AM4",
    "A520": "AM4",
    "X570": "AM4",
    "B650": "AM5",
    "X670": "AM5",
    "A620": "AM5",
}


def _read(path: Path) -> str | None:
    try:
        return path.read_text(errors="replace").strip() or None
    except OSError:
        return None


def _socket(model: str | None) -> str | None:
    upper = (model or "").upper()
    for chipset, socket in _SOCKETS.items():
        if chipset in upper:
            return socket
    return None


def read_board(dmi_dir: Path) -> BoardInfo:
    """Read board vendor/model from a DMI directory and derive the CPU socket."""
    vendor = _read(dmi_dir / "board_vendor")
    model = _read(dmi_dir / "board_name")
    return BoardInfo(vendor=vendor, model=model, socket=_socket(model))
