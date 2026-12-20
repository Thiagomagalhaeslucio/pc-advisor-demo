from pc_advisor import collect as collect_pkg
from pc_advisor.collect import collect_profile
from pc_advisor.models import HardwareProfile
from pc_advisor.runner import ALLOWED_COMMANDS

from .test_collect_parsers import fx


def _fake_run(outputs):
    def run(key, timeout=5.0):
        assert key in ALLOWED_COMMANDS
        return outputs.get(key)

    return run


def test_profile_without_root(monkeypatch, tmp_path):
    outs = {
        "lscpu": fx("lscpu_sample.txt"),
        "lspci": fx("lspci_sample.txt"),
        "lsblk": fx("lsblk_sample.json"),
        "dmidecode_memory": None,
    }
    monkeypatch.setattr(collect_pkg, "run_allowed", _fake_run(outs))
    monkeypatch.setattr(collect_pkg, "MEMINFO_PATH", _write(tmp_path, "meminfo_sample.txt"))
    monkeypatch.setattr(collect_pkg, "DMI_DIR", tmp_path / "nodmi")
    p = collect_profile()
    assert isinstance(p, HardwareProfile)
    assert p.cpu.model == "AMD Ryzen 5 5500"
    for f in ("memory.modules", "memory.speed_mhz", "memory.channels"):
        assert f in p.missing
    assert "cpu.model" not in p.missing


def test_profile_everything_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(collect_pkg, "run_allowed", _fake_run({}))
    monkeypatch.setattr(collect_pkg, "MEMINFO_PATH", tmp_path / "nope")
    monkeypatch.setattr(collect_pkg, "DMI_DIR", tmp_path / "nope")
    p = collect_profile()
    for f in (
        "cpu.model",
        "cpu.cores",
        "cpu.threads",
        "gpus",
        "storage",
        "memory.total_gb",
        "board.model",
        "board.vendor",
    ):
        assert f in p.missing


def test_profile_has_no_identifiers(monkeypatch, tmp_path):
    import socket

    outs = {
        "lscpu": fx("lscpu_sample.txt"),
        "lspci": fx("lspci_sample.txt"),
        "lsblk": fx("lsblk_sample.json"),
        "dmidecode_memory": fx("dmidecode_memory_sample.txt"),
    }
    monkeypatch.setattr(collect_pkg, "run_allowed", _fake_run(outs))
    monkeypatch.setattr(collect_pkg, "MEMINFO_PATH", _write(tmp_path, "meminfo_sample.txt"))
    dmi = tmp_path / "dmi"
    dmi.mkdir()
    (dmi / "board_vendor").write_text("ASRock\n")
    (dmi / "board_name").write_text("B450M-HDV R4.0\n")
    (dmi / "board_serial").write_text("SERIAL-XYZ-999\n")
    (dmi / "product_uuid").write_text("11111111-2222-3333-4444-555555555555\n")
    monkeypatch.setattr(collect_pkg, "DMI_DIR", dmi)
    dumped = collect_pkg.collect_profile().model_dump_json()
    low = dumped.lower()
    assert "serial" not in low and "xyz-999" not in low and "11111111" not in low
    assert socket.gethostname().lower() not in low
    import getpass
    import re

    assert getpass.getuser().lower() not in low
    assert not re.search(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", low)
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", low)


def _write(tmp_path, fixture):
    p = tmp_path / "meminfo"
    p.write_text(fx(fixture))
    return p
