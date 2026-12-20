import pytest

from pc_advisor.data.loader import DEFAULT_DATA_DIR, Rule, load_database
from pc_advisor.engine.rules import Dependency, resolve_dependencies
from pc_advisor.models import (
    BoardInfo,
    CpuInfo,
    GpuInfo,
    HardwareProfile,
    MemoryInfo,
    StorageInfo,
)


@pytest.fixture(scope="module")
def db():
    return load_database(DEFAULT_DATA_DIR)


def user_profile(**overrides) -> HardwareProfile:
    """The user's real PC: Ryzen 5 5500, 16 GB DDR4 2x8, RX 6600, ASRock B450M-HDV R4.0."""
    data = {
        "cpu": CpuInfo(model="AMD Ryzen 5 5500", cores=6, threads=12),
        "gpus": [GpuInfo(vendor="AMD", model="Radeon RX 6600")],
        "memory": MemoryInfo(total_gb=16.0, modules=2, speed_mhz=3200, channels=2),
        "storage": [StorageInfo(model="Lexar NM620", size_gb=1000.0, kind="nvme")],
        "board": BoardInfo(vendor="ASRock", model="B450M-HDV R4.0", socket="AM4"),
        "missing": [],
    }
    data.update(overrides)
    return HardwareProfile(**data)


def empty_profile() -> HardwareProfile:
    return HardwareProfile(
        cpu=CpuInfo(),
        gpus=[],
        memory=MemoryInfo(),
        storage=[],
        board=BoardInfo(),
        missing=["cpu.model", "gpus", "board.model"],
    )


def kinds(deps):
    return [(d.kind, d.severity) for d in deps]


# --- plan behaviour ------------------------------------------------------------------------


def test_5700x3d_needs_bios_and_warns_weak_vrm(db):
    deps = resolve_dependencies(user_profile(), db.cpus["ryzen_7_5700x3d"], db)
    bios = [d for d in deps if d.kind == "bios"]
    assert len(bios) == 1
    assert "P10.01" in bios[0].message_pt
    assert "{" not in bios[0].message_pt
    board = [d for d in deps if d.kind == "motherboard"]
    assert len(board) == 1
    assert board[0].severity == "warn"
    assert "VRM fraco" in board[0].message_pt
    assert "105 W" in board[0].message_pt
    assert board[0].suggest == ["msi_mag_b550_tomahawk"]
    assert ("cooler", "info") in kinds(deps)
    assert not any(d.severity == "blocker" for d in deps)


def test_5600_same_socket_low_tdp_has_no_motherboard_dependency(db):
    deps = resolve_dependencies(user_profile(), db.cpus["ryzen_5_5600"], db)
    assert not any(d.kind == "motherboard" for d in deps)
    # Still needs the board's minimum BIOS for it.
    assert [d.kind for d in deps] == ["bios"]
    assert "P4.90" in deps[0].message_pt


def test_am5_cpu_blocks_needing_new_board_and_ddr5(db):
    deps = resolve_dependencies(user_profile(), db.cpus["ryzen_5_7600"], db)
    blockers = [d for d in deps if d.severity == "blocker"]
    assert {d.kind for d in blockers} == {"motherboard", "ram"}
    board = next(d for d in blockers if d.kind == "motherboard")
    ram = next(d for d in blockers if d.kind == "ram")
    assert "AM5" in board.message_pt
    assert "placa-mãe" in board.message_pt
    assert "DDR5" in ram.message_pt
    assert board.suggest == ["msi_mag_b650_tomahawk_wifi"]
    assert ram.suggest == ["ddr5_2x16_6000"]
    # Not an AM4 board issue, no BIOS talk for a CPU that doesn't fit at all.
    assert not any(d.kind == "bios" for d in deps)


def test_gpu_above_psu_headroom_needs_psu(db):
    deps = resolve_dependencies(user_profile(), db.gpus["rtx_4070"], db, psu_watts=450)
    assert kinds(deps) == [("psu", "warn")]
    assert "650 W" in deps[0].message_pt
    assert "450 W" in deps[0].message_pt


def test_gpu_within_psu_headroom_has_no_dependency(db):
    assert resolve_dependencies(user_profile(), db.gpus["rtx_4070"], db, psu_watts=750) == []


def test_gpu_psu_unknown_is_info_not_warn(db):
    deps = resolve_dependencies(user_profile(), db.gpus["rtx_4070"], db)
    assert kinds(deps) == [("psu", "info")]
    assert "650 W" in deps[0].message_pt


def test_unknown_board_returns_info_and_does_not_raise(db):
    profile = user_profile(board=BoardInfo(vendor="Foo", model="X999 Mystery", socket=None))
    deps = resolve_dependencies(profile, db.cpus["ryzen_5_5600"], db)
    assert len(deps) == 1
    dep = deps[0]
    assert dep == Dependency(kind="motherboard", severity="info", message_pt=dep.message_pt)
    assert "não conheço essa placa" in dep.message_pt.lower()
    assert "X999 Mystery" in dep.message_pt


def test_unknown_board_never_claims_board_problems(db):
    profile = user_profile(board=BoardInfo(vendor="Foo", model="X999 Mystery", socket="AM4"))
    for cpu in db.cpus.values():
        deps = resolve_dependencies(profile, cpu, db)
        assert not any(d.severity in ("warn", "blocker") for d in deps), (cpu.id, deps)
        assert ("motherboard", "info") in kinds(deps)


def test_undetected_board_returns_info(db):
    deps = resolve_dependencies(user_profile(board=BoardInfo()), db.cpus["ryzen_5_5600"], db)
    assert kinds(deps) == [("motherboard", "info")]
    assert "não conheço essa placa" in deps[0].message_pt.lower()


def test_unknown_board_note_only_when_rules_need_the_board(db):
    profile = user_profile(board=BoardInfo())
    deps = resolve_dependencies(profile, db.gpus["rtx_4070"], db, psu_watts=750)
    assert deps == []


# --- missing / unknown data ----------------------------------------------------------------


def test_unknown_cpu_gives_no_false_socket_blocker(db):
    profile = user_profile(cpu=CpuInfo(model="Intel Core i5-12400"))
    deps = resolve_dependencies(profile, db.motherboards["msi_mag_b650_tomahawk_wifi"], db)
    # The current board is known (DDR4), so the RAM blocker is a real fact...
    assert ("ram", "blocker") in kinds(deps)
    # ...but nothing may be claimed about the unknown CPU's socket.
    assert not any(d.kind == "motherboard" for d in deps)


def test_known_cpu_board_candidate_socket_blocker(db):
    deps = resolve_dependencies(user_profile(), db.motherboards["msi_mag_b650_tomahawk_wifi"], db)
    # Same severity -> rules.json order (board_ram_type_vs_current comes first).
    assert kinds(deps) == [("ram", "blocker"), ("motherboard", "blocker"), ("bios", "info")]
    assert "Ryzen 5 5500" in deps[1].message_pt
    deps = resolve_dependencies(user_profile(), db.motherboards["msi_mag_b550_tomahawk"], db)
    assert not any(d.severity == "blocker" for d in deps)


def test_empty_profile_never_raises_or_warns(db):
    profile = empty_profile()
    for group in ("cpu", "gpu", "ram", "storage", "motherboard", "psu"):
        for part in db.group(group).values():
            deps = resolve_dependencies(profile, part, db)
            assert all(isinstance(d, Dependency) for d in deps)
            assert not any(d.severity in ("warn", "blocker") for d in deps), (part.id, deps)
            for d in deps:
                assert "{" not in d.message_pt and "}" not in d.message_pt


def test_unknown_gpu_gives_no_psu_claim(db):
    profile = user_profile(gpus=[GpuInfo(vendor="AMD", model="Radeon RX 6600 XT")])
    deps = resolve_dependencies(profile, db.psus["psu_450w_bronze"], db)
    assert deps == []


def test_two_known_gpus_are_ambiguous(db):
    profile = user_profile(
        gpus=[
            GpuInfo(vendor="AMD", model="Radeon RX 6600"),
            GpuInfo(vendor="NVIDIA", model="GeForce RTX 4070"),
        ]
    )
    assert resolve_dependencies(profile, db.psus["psu_450w_bronze"], db) == []


def test_known_gpu_psu_candidate_too_small(db):
    profile = user_profile(gpus=[GpuInfo(vendor="NVIDIA", model="GeForce RTX 4070")])
    deps = resolve_dependencies(profile, db.psus["psu_550w_bronze"], db)
    assert kinds(deps) == [("psu", "warn")]
    # The user's RX 6600 (450 W) is covered by a 450 W PSU.
    assert resolve_dependencies(user_profile(), db.psus["psu_450w_bronze"], db) == []


def test_ram_candidates_against_user_board(db):
    deps = resolve_dependencies(user_profile(), db.ram["ddr5_2x16_6000"], db)
    assert kinds(deps) == [("motherboard", "blocker")]
    assert resolve_dependencies(user_profile(), db.ram["ddr4_2x16_3200"], db) == []


def test_storage_gen4_on_gen3_board_is_info(db):
    board = db.motherboards["asrock_b450m_hdv_r40"]
    deps = resolve_dependencies(user_profile(), db.storage["nvme_gen4_1tb"], db)
    if board.m2_pcie_gen is not None and board.m2_pcie_gen < 4:
        assert kinds(deps) == [("motherboard", "info")]
    else:
        assert deps == []
    assert resolve_dependencies(user_profile(), db.storage["sata_ssd_1tb"], db) == []


# --- engine mechanics with synthetic rules ------------------------------------------------


def _with_rules(db, *rules):
    return db.model_copy(update={"rules": [Rule.model_validate(r) for r in rules]})


def test_output_ordered_by_severity_then_rule_order_and_deduplicated(db):
    base = {"applies_to": "cpu", "requires": []}
    rules = [
        {**base, "id": "a", "kind": "cooler", "severity": "info", "message_pt": "info 1"},
        {**base, "id": "b", "kind": "bios", "severity": "warn", "message_pt": "warn 1"},
        {**base, "id": "c", "kind": "ram", "severity": "blocker", "message_pt": "blk 1"},
        {**base, "id": "d", "kind": "bios", "severity": "warn", "message_pt": "warn 1"},
        {**base, "id": "e", "kind": "psu", "severity": "warn", "message_pt": "warn 2"},
        {**base, "id": "f", "kind": "ram", "severity": "blocker", "message_pt": "blk 0"},
    ]
    deps = resolve_dependencies(user_profile(), db.cpus["ryzen_5_5600"], _with_rules(db, *rules))
    assert [d.message_pt for d in deps] == ["blk 1", "blk 0", "warn 1", "warn 2", "info 1"]
    again = resolve_dependencies(user_profile(), db.cpus["ryzen_5_5600"], _with_rules(db, *rules))
    assert deps == again


def test_placeholders_render_question_mark_for_unknown(db):
    rule = {
        "id": "p",
        "applies_to": "cpu",
        "requires": [],
        "kind": "bios",
        "severity": "info",
        "message_pt": "{candidate.name} em {board.name} BIOS {min_bios} cooler {candidate.cooler_included}",
    }
    profile = user_profile(board=BoardInfo())
    deps = resolve_dependencies(profile, db.cpus["ryzen_5_7600"], _with_rules(db, rule))
    msgs = [d.message_pt for d in deps if d.kind == "bios"]
    assert msgs == ["AMD Ryzen 5 7600 em ? BIOS ? cooler True"]


def test_min_bios_question_mark_when_cpu_not_in_list(db):
    rule = {
        "id": "p",
        "applies_to": "cpu",
        "requires": [],
        "kind": "bios",
        "severity": "info",
        "message_pt": "BIOS {min_bios}",
    }
    deps = resolve_dependencies(user_profile(), db.cpus["ryzen_5_7600"], _with_rules(db, rule))
    assert [d.message_pt for d in deps] == ["BIOS ?"]


def test_placeholder_values_are_not_reinterpreted(db):
    # A detected/DB value containing braces must be inserted literally, not expanded again.
    cpu = db.cpus["ryzen_5_5600"].model_copy(update={"name": "{board.name} {min_bios}"})
    rule = {
        "id": "p",
        "applies_to": "cpu",
        "requires": [],
        "kind": "bios",
        "severity": "info",
        "message_pt": "X {candidate.name} Y",
    }
    deps = resolve_dependencies(user_profile(), cpu, _with_rules(db, rule))
    assert [d.message_pt for d in deps] == ["X {board.name} {min_bios} Y"]


def test_requires_unknown_does_not_emit_but_false_does(db):
    def rule(op_cond):
        return {
            "id": "q",
            "applies_to": "gpu",
            "requires": [op_cond],
            "kind": "psu",
            "severity": "warn",
            "message_pt": "m",
        }

    gpu = db.gpus["rx_6600"]
    unknown = {"left": "user.psu_watts", "op": "ge", "value": 1}
    false = {"left": "candidate.tdp_w", "op": "lt", "value": 1}
    both = _with_rules(db, {**rule(unknown), "requires": [unknown, false]})
    assert resolve_dependencies(user_profile(), gpu, _with_rules(db, rule(unknown))) == []
    assert len(resolve_dependencies(user_profile(), gpu, _with_rules(db, rule(false)))) == 1
    # One false condition is enough, even when another is unknown.
    assert len(resolve_dependencies(user_profile(), gpu, both)) == 1


@pytest.mark.parametrize(
    ("cond", "applies"),
    [
        ({"left": "candidate.socket", "op": "ne", "value": "AM5"}, True),
        ({"left": "candidate.tdp_w", "op": "gt", "value": 64}, True),
        ({"left": "candidate.tdp_w", "op": "lt", "value": 65}, False),
        ({"left": "candidate.tdp_w", "op": "ge", "value": 65}, True),
        ({"left": "candidate.socket", "op": "in", "value": ["AM4"]}, True),
        ({"left": "candidate.socket", "op": "not_in", "value": ["AM4"]}, False),
        ({"left": "candidate.id", "op": "not_in", "right": "board.cpu_support"}, False),
        ({"left": "candidate.tags", "op": "contains", "value": "budget"}, True),
        ({"left": "candidate.tags", "op": "not_contains", "value": "budget"}, False),
        ({"left": "candidate.min_bios", "op": "is_null"}, True),
        ({"left": "candidate.min_bios", "op": "not_null"}, False),
        ({"left": "user.psu_watts", "op": "not_null"}, False),
        # Unknown side in `when` -> rule does not apply.
        ({"left": "user.psu_watts", "op": "gt", "value": 1}, False),
        ({"left": "user.psu_watts", "op": "le", "value": 1}, False),
    ],
)
def test_operators_in_when(db, cond, applies):
    cpu = db.cpus["ryzen_5_5600"]
    if cond.get("value") == "budget" and "budget" not in cpu.tags:
        cpu = cpu.model_copy(update={"tags": [*cpu.tags, "budget"]})
    rule = {
        "id": "w",
        "applies_to": "cpu",
        "when": [cond],
        "requires": [],
        "kind": "bios",
        "severity": "info",
        "message_pt": "fired",
    }
    deps = resolve_dependencies(user_profile(), cpu, _with_rules(db, rule))
    assert (deps == [Dependency(kind="bios", severity="info", message_pt="fired")]) is applies


def test_rule_for_other_category_is_ignored(db):
    rule = {
        "id": "o",
        "applies_to": "gpu",
        "requires": [],
        "kind": "psu",
        "severity": "blocker",
        "message_pt": "nope",
    }
    assert (
        resolve_dependencies(user_profile(), db.cpus["ryzen_5_5600"], _with_rules(db, rule)) == []
    )


# --- motherboard candidate: BIOS support of the current CPU ---------------------------------


def test_board_without_support_list_gets_bios_info(db):
    deps = resolve_dependencies(user_profile(), db.motherboards["msi_mag_b550_tomahawk"], db)
    bios = [d for d in deps if d.kind == "bios"]
    assert [d.severity for d in bios] == ["info"]
    assert "lista de CPUs/BIOS" in bios[0].message_pt
    assert "fabricante" in bios[0].message_pt
    assert "{" not in bios[0].message_pt


def test_board_with_support_list_warns_min_bios_for_current_cpu(db):
    # A candidate board with a curated list that names the user's current CPU.
    board = db.motherboards["asrock_b450m_hdv_r40"]
    other = board.model_copy(update={"id": "b450_other", "name": "Outra B450"})
    deps = resolve_dependencies(user_profile(), other, db)
    bios = [d for d in deps if d.kind == "bios"]
    assert [d.severity for d in bios] == ["warn"]
    assert "P4.90" in bios[0].message_pt
    assert "Outra B450" in bios[0].message_pt


def test_board_bios_rules_silent_when_current_cpu_unknown(db):
    board = db.motherboards["asrock_b450m_hdv_r40"]
    other = board.model_copy(update={"id": "b450_other"})
    deps = resolve_dependencies(user_profile(cpu=CpuInfo()), other, db)
    assert [d for d in deps if d.kind == "bios"] == []
