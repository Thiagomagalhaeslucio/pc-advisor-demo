import json
from pathlib import Path

from pc_advisor.collect.board import read_board
from pc_advisor.collect.cpu import parse_lscpu
from pc_advisor.collect.gpu import parse_lspci
from pc_advisor.collect.memory import parse_meminfo
from pc_advisor.collect.storage import parse_lsblk

FIX = Path(__file__).parent.parent / "fixtures"


def fx(name: str) -> str:
    return (FIX / name).read_text()


def test_cpu_sample_pc():
    cpu = parse_lscpu(fx("lscpu_sample.txt"))
    assert cpu.model == "AMD Ryzen 5 5500"
    assert cpu.cores == 6
    assert cpu.threads == 12


def test_cpu_none_and_empty():
    for text in (None, ""):
        cpu = parse_lscpu(text)
        assert cpu.model is None and cpu.cores is None and cpu.threads is None


def test_gpu_sample_pc():
    gpus = parse_lspci(fx("lspci_sample.txt"))
    assert len(gpus) == 1
    assert gpus[0].vendor == "AMD"
    assert gpus[0].model == "Radeon RX 6600"


def test_gpu_sample_pc_keeps_raw_device_name():
    """lspci lists RX 6600/6600 XT/6600M under one id: keep the full name so the engine can
    say it may be a variant instead of asserting "RX 6600" with certainty."""
    gpu = parse_lspci(fx("lspci_sample.txt"))[0]
    assert gpu.raw_model == "Navi 23 [Radeon RX 6600/6600 XT/6600M]"
    assert "6600/6600 XT/6600M" in gpu.raw_model
    assert gpu.model == "Radeon RX 6600"  # unchanged: rules/matching rely on it


def test_gpu_raw_model_without_brackets():
    gpus = parse_lspci(fx("lspci_multi_gpu.txt"))
    assert gpus[0].raw_model == "UHD Graphics 630"
    assert gpus[1].raw_model == "GA106 [GeForce RTX 3060]"


def test_gpu_raw_model_defaults_to_none():
    from pc_advisor.models import GpuInfo

    assert GpuInfo(vendor="AMD", model="Radeon RX 6600").raw_model is None


def test_gpu_multiple():
    gpus = parse_lspci(fx("lspci_multi_gpu.txt"))
    assert [g.vendor for g in gpus] == ["Intel", "NVIDIA"]
    assert gpus[1].model == "GeForce RTX 3060"


def test_gpu_integrated_only():
    gpus = parse_lspci(fx("lspci_integrated_only.txt"))
    assert len(gpus) == 1 and gpus[0].vendor == "AMD"
    assert "Radeon Vega" in gpus[0].model


def test_gpu_none_empty_no_gpu():
    assert parse_lspci(None) == []
    assert parse_lspci("") == []
    assert parse_lspci(fx("lspci_no_gpu.txt")) == []


def test_memory_with_dmidecode():
    mem = parse_meminfo(fx("meminfo_sample.txt"), fx("dmidecode_memory_sample.txt"))
    assert mem.total_gb == 15.5
    assert mem.modules == 2
    assert mem.speed_mhz == 3200
    assert mem.channels == 2


def test_memory_without_dmidecode():
    for dmi in (None, ""):
        mem = parse_meminfo(fx("meminfo_sample.txt"), dmi)
        assert mem.total_gb == 15.5
        assert mem.modules is None and mem.speed_mhz is None and mem.channels is None


def test_memory_nothing():
    mem = parse_meminfo(None, None)
    assert mem.total_gb is None


def test_storage_sample_pc():
    disks = parse_lsblk(fx("lsblk_sample.json"))
    assert len(disks) == 1
    assert disks[0].kind == "nvme"
    assert abs(disks[0].size_gb - 953.9) < 0.1
    assert "Lexar" in disks[0].model


def test_storage_two_disks_and_kinds():
    disks = parse_lsblk(fx("lsblk_two_disks.json"))
    assert [d.kind for d in disks] == ["nvme", "hdd", "ssd"]  # loop ignored
    assert abs(disks[1].size_gb - 1.8 * 1024) < 0.1


def test_storage_bad_input():
    assert parse_lsblk(None) == []
    assert parse_lsblk("") == []
    assert parse_lsblk("not json") == []
    assert parse_lsblk(json.dumps({"x": 1})) == []


def _dmi(tmp_path, vendor, name):
    (tmp_path / "board_vendor").write_text(vendor + "\n")
    (tmp_path / "board_name").write_text(name + "\n")
    (tmp_path / "board_serial").write_text("SECRET123\n")
    return tmp_path


def test_board_sample_pc(tmp_path):
    b = read_board(_dmi(tmp_path, "ASRock", "B450M-HDV R4.0"))
    assert b.vendor == "ASRock"
    assert b.model == "B450M-HDV R4.0"
    assert b.socket == "AM4"
    assert "SECRET" not in b.model_dump_json()


def test_board_sockets(tmp_path):
    assert read_board(_dmi(tmp_path, "X", "ROG STRIX X670E-F")).socket == "AM5"
    assert read_board(_dmi(tmp_path, "X", "Z790 Foo")).socket is None


def test_board_missing_dir(tmp_path):
    b = read_board(tmp_path / "nope")
    assert b.vendor is None and b.model is None and b.socket is None


def test_storage_skips_zram_and_removable():
    disks = parse_lsblk(fx("lsblk_zram_usb.json"))
    assert len(disks) == 1 and disks[0].kind == "nvme"


def _dmi_banks(*banks):
    blocks = ["Handle 0x1, DMI type 16\nPhysical Memory Array\n\tUse: System Memory"]
    for i, b in enumerate(banks):
        blocks.append(
            f"Handle 0x{i + 10}, DMI type 17\nMemory Device\n\tSize: 8 GB\n"
            f"\tLocator: DIMM {i}\n\tBank Locator: {b}\n\tSpeed: 3200 MT/s"
        )
    return "\n\n".join(blocks) + "\n"


def test_channels_two():
    mem = parse_meminfo(None, _dmi_banks("P0 CHANNEL A", "P0 CHANNEL B"))
    assert mem.channels == 2


def test_channels_one_when_same_channel():
    mem = parse_meminfo(None, _dmi_banks("P0 CHANNEL A", "P0 CHANNEL A"))
    assert mem.channels == 1 and mem.modules == 2


def test_channels_camelcase_style():
    assert parse_meminfo(None, _dmi_banks("ChannelA-DIMM0", "ChannelB-DIMM0")).channels == 2


def test_channels_unknown_for_bank_style():
    mem = parse_meminfo(None, _dmi_banks("BANK 0", "BANK 1"))
    assert mem.channels is None and mem.modules == 2


def test_channels_unknown_for_not_specified():
    assert parse_meminfo(None, _dmi_banks("Not Specified", "Not Specified")).channels is None
