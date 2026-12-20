"""CPU parser (lscpu output in the C locale)."""

from pc_advisor.models import CpuInfo


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def parse_lscpu(text: str | None) -> CpuInfo:
    """Parse ``lscpu`` text (C locale) into a CpuInfo; unknown fields are None."""
    fields: dict[str, str] = {}
    for line in (text or "").splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields.setdefault(key.strip(), value.strip())
    model = fields.get("Model name") or None
    threads = _int(fields.get("CPU(s)"))
    per_socket = _int(fields.get("Core(s) per socket"))
    sockets = _int(fields.get("Socket(s)")) or 1
    cores = per_socket * sockets if per_socket else None
    return CpuInfo(model=model, cores=cores, threads=threads)
