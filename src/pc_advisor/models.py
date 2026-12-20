"""Pydantic models describing the hardware profile. No identifiers are stored."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CpuInfo(_Model):
    """CPU model name and core/thread counts."""

    model: str | None = None
    cores: int | None = None
    threads: int | None = None


class GpuInfo(_Model):
    """A graphics adapter (vendor and model only).

    ``model`` is the first model of the device name (``"Radeon RX 6600"``); ``raw_model`` keeps
    the full device name exactly as lspci reports it (``"Navi 23 [Radeon RX 6600/6600 XT/6600M]"``),
    which can list several variants sharing one PCI id. It never holds serials or addresses.
    """

    vendor: str
    model: str
    raw_model: str | None = None


class MemoryInfo(_Model):
    """RAM size and, when dmidecode is readable, module layout."""

    total_gb: float | None = None
    modules: int | None = None
    speed_mhz: int | None = None
    channels: int | None = None


class StorageInfo(_Model):
    """A physical disk."""

    model: str | None = None
    size_gb: float
    kind: Literal["nvme", "ssd", "hdd"]


class BoardInfo(_Model):
    """Motherboard vendor, model and derived CPU socket."""

    vendor: str | None = None
    model: str | None = None
    socket: str | None = None


class HardwareProfile(_Model):
    """Full hardware profile plus the list of fields that could not be read."""

    cpu: CpuInfo
    gpus: list[GpuInfo]
    memory: MemoryInfo
    storage: list[StorageInfo]
    board: BoardInfo
    missing: list[str]
