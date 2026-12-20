"""Acceptance: the report for the user's real PC (fixtures from this machine)."""

from pathlib import Path

import pytest

from pc_advisor import collect as collect_pkg
from pc_advisor.data.loader import DEFAULT_DATA_DIR, load_database
from pc_advisor.engine.matching import match_part
from pc_advisor.engine.recommend import Report, build_report
from pc_advisor.engine.rules import resolve_dependencies
from pc_advisor.models import HardwareProfile, MemoryInfo
from pc_advisor.runner import ALLOWED_COMMANDS

FIXTURES = Path(__file__).parent.parent / "fixtures"


def fx(name: str) -> str:
    return (FIXTURES / name).read_text()


@pytest.fixture(scope="module")
def db():
    return load_database(DEFAULT_DATA_DIR)


@pytest.fixture
def user_profile(monkeypatch, tmp_path) -> HardwareProfile:
    outs = {
        "lscpu": fx("lscpu_sample.txt"),
        "lspci": fx("lspci_sample.txt"),
        "lsblk": fx("lsblk_sample.json"),
        "dmidecode_memory": fx("dmidecode_memory_sample.txt"),
    }

    def fake_run(key, timeout=5.0):
        assert key in ALLOWED_COMMANDS
        return outs.get(key)

    meminfo = tmp_path / "meminfo"
    meminfo.write_text(fx("meminfo_sample.txt"))
    dmi = tmp_path / "dmi"
    dmi.mkdir()
    (dmi / "board_vendor").write_text("ASRock\n")
    (dmi / "board_name").write_text("B450M-HDV R4.0\n")
    monkeypatch.setattr(collect_pkg, "run_allowed", fake_run)
    monkeypatch.setattr(collect_pkg, "MEMINFO_PATH", meminfo)
    monkeypatch.setattr(collect_pkg, "DMI_DIR", dmi)
    return collect_pkg.collect_profile()


def cpu_options(report: Report):
    cpu = next(r for r in report.recommendations if r.component == "cpu")
    return [o for o in [cpu.best_now, cpu.longevity, *cpu.alternatives] if o is not None]


def test_sample_pc_is_fully_recognised(user_profile, db):
    assert match_part(user_profile.cpu.model, db.cpus).id == "ryzen_5_5500"
    assert match_part(user_profile.board.model, db.motherboards).id == "asrock_b450m_hdv_r40"
    assert match_part(user_profile.storage[0].model, db.storage).id == "lexar_nm620_1tb"


def test_cpu_options_carry_board_vrm_and_bios_dependencies(user_profile, db):
    options = cpu_options(build_report(user_profile, db, "gaming"))
    assert options
    messages = " ".join(d.message_pt.lower() for o in options for d in o.dependencies)
    assert "vrm" in messages, "a CPU option must warn about the weak-VRM board"
    assert "bios" in messages, "a CPU option must mention the BIOS requirement"
    assert any(d.kind == "motherboard" for o in options for d in o.dependencies)


def test_single_channel_bottleneck_when_applicable(user_profile, db):
    # The real PC is verified dual channel: no claim. Single channel: the claim appears.
    assert not any("canal" in b for b in build_report(user_profile, db, "gaming").bottlenecks)
    single = user_profile.model_copy(
        update={"memory": MemoryInfo(total_gb=16.0, modules=1, speed_mhz=3200, channels=1)}
    )
    assert any("canal único" in b for b in build_report(single, db, "gaming").bottlenecks)


@pytest.mark.parametrize("scenario", ["gaming", "work", "video_editing"])
def test_best_now_never_has_an_undeclared_blocker(user_profile, db, scenario):
    report = build_report(user_profile, db, scenario)
    for rec in report.recommendations:
        if rec.best_now is None:
            continue
        candidate = db.get(rec.best_now.part_id)
        assert candidate is not None
        fresh = resolve_dependencies(user_profile, candidate, db)
        assert rec.best_now.dependencies == fresh
        for dep in fresh:
            if dep.severity == "blocker":
                # a blocker is allowed only if it is declared with a concrete suggestion
                assert dep.message_pt and dep.suggest, (rec.component, dep)
