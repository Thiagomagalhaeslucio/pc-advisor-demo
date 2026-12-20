import pytest

from pc_advisor.data.loader import DEFAULT_DATA_DIR, load_database
from pc_advisor.engine.bottlenecks import find_bottlenecks
from pc_advisor.engine.recommend import (
    SCENARIO_WEIGHTS,
    Option,
    Recommendation,
    Report,
    build_report,
)
from pc_advisor.engine.rules import resolve_dependencies
from pc_advisor.models import (
    BoardInfo,
    CpuInfo,
    GpuInfo,
    HardwareProfile,
    MemoryInfo,
    StorageInfo,
)

COMPONENTS = {"cpu", "gpu", "ram", "storage", "motherboard", "psu"}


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


def rec(report: Report, component: str) -> Recommendation:
    return next(r for r in report.recommendations if r.component == component)


def options(r: Recommendation) -> list[Option]:
    return [o for o in [r.best_now, r.longevity, *r.alternatives] if o is not None]


# --- plan behaviour ------------------------------------------------------------------------


def test_cpu_gaming_has_best_now_and_stronger_longevity_with_dependencies(db):
    report = build_report(user_profile(), db, "gaming")
    cpu = rec(report, "cpu")
    assert cpu.best_now is not None
    assert cpu.longevity is not None
    best = db.cpus[cpu.best_now.part_id]
    longevity = db.cpus[cpu.longevity.part_id]
    assert longevity.perf_score > best.perf_score
    # Dependencies come straight from the Task 5 rules engine.
    assert cpu.best_now.dependencies == resolve_dependencies(user_profile(), best, db)
    assert cpu.longevity.dependencies == resolve_dependencies(user_profile(), longevity, db)
    assert cpu.best_now.dependencies  # 5700X3D-class pick needs BIOS/cooler notes
    assert cpu.longevity.dependencies


def test_cpu_gaming_picks_are_the_expected_parts(db):
    cpu = rec(build_report(user_profile(), db, "gaming"), "cpu")
    # Best gain per price tier without blockers: 5700X3D (+26 for $$).
    assert cpu.best_now.part_id == "ryzen_7_5700x3d"
    assert not any(d.severity == "blocker" for d in cpu.best_now.dependencies)
    # Strongest overall is AM5: the board swap is explained by the dependencies.
    assert cpu.longevity.part_id == "ryzen_7_7800x3d"
    blockers = [d for d in cpu.longevity.dependencies if d.severity == "blocker"]
    assert {d.kind for d in blockers} == {"motherboard", "ram"}
    assert all(d.suggest for d in blockers)
    assert cpu.best_now.name == "AMD Ryzen 7 5700X3D"
    assert cpu.best_now.price_tier == "$$"
    assert "%" in cpu.best_now.expected_gain


def test_single_channel_16gb_is_a_bottleneck(db):
    profile = user_profile(memory=MemoryInfo(total_gb=16.0, modules=1, speed_mhz=3200, channels=1))
    report = build_report(profile, db, "gaming")
    assert any("canal único" in b for b in report.bottlenecks)


def test_dual_channel_is_not_flagged(db):
    report = build_report(user_profile(), db, "gaming")
    assert not any("canal único" in b for b in report.bottlenecks)


def test_unverified_channels_make_no_channel_claim(db):
    # Unknown channels, but other bottlenecks exist: the output is non-empty yet silent on channels.
    profile = user_profile(
        memory=MemoryInfo(total_gb=7.7, modules=1, channels=None),
        storage=[StorageInfo(model="WDC", size_gb=1000.0, kind="hdd")],
    )
    found = find_bottlenecks(profile, "gaming")
    assert len(found) >= 2  # low RAM and HDD-only really are reported
    report = build_report(profile, db, "gaming")
    assert report.bottlenecks == found
    for text in [*found, *report.bottlenecks]:
        assert "canal" not in text.lower()
        assert "channel" not in text.lower()


def test_video_editing_changes_ram_or_cpu_order_or_choice(db):
    gaming = build_report(user_profile(), db, "gaming")
    video = build_report(user_profile(), db, "video_editing")

    def picks(report, component):
        return [o.part_id for o in options(rec(report, component))]

    def order(report):
        return [r.component for r in report.recommendations]

    assert picks(gaming, "ram") != picks(video, "ram") or picks(gaming, "cpu") != picks(
        video, "cpu"
    )
    # Video editing puts the CPU and RAM ahead of the GPU.
    assert order(gaming).index("gpu") < order(gaming).index("cpu")
    assert order(video).index("cpu") < order(video).index("gpu")
    assert order(video).index("ram") < order(video).index("gpu")


def test_video_editing_ranks_ram_capacity_higher(db):
    gaming = rec(build_report(user_profile(), db, "gaming"), "ram")
    video = rec(build_report(user_profile(), db, "video_editing"), "ram")
    g_alt = [o.part_id for o in gaming.alternatives]
    v_alt = [o.part_id for o in video.alternatives]
    # 64 GB DDR4 beats 32 GB DDR5 for editing, not for gaming.
    assert g_alt.index("ddr5_2x16_6000") < g_alt.index("ddr4_2x32_3200")
    assert v_alt.index("ddr4_2x32_3200") < v_alt.index("ddr5_2x16_6000")


def test_unknown_part_says_unknown_and_invents_no_options(db):
    profile = user_profile(cpu=CpuInfo(model="Intel Core i5-12400", cores=6, threads=12))
    cpu = rec(build_report(profile, db, "gaming"), "cpu")
    assert "peça desconhecida" in cpu.current_note.lower()
    assert "Intel Core i5-12400" in cpu.current_note
    assert cpu.best_now is None
    assert cpu.longevity is None
    assert cpu.alternatives == []


def test_report_carries_db_date_and_scenario(db):
    report = build_report(user_profile(), db, "work")
    assert report.db_updated == db.updated
    assert report.scenario == "work"


@pytest.mark.parametrize("scenario", ["gaming", "work", "video_editing"])
def test_no_option_is_equal_or_worse_than_current(db, scenario):
    report = build_report(user_profile(), db, scenario, psu_watts=550)
    current = {
        "cpu": db.cpus["ryzen_5_5500"],
        "gpu": db.gpus["rx_6600"],
        "ram": db.ram["ddr4_2x8_3200"],
        "motherboard": db.motherboards["asrock_b450m_hdv_r40"],
        "psu": db.psus["psu_550w_bronze"],
    }
    for r in report.recommendations:
        for o in options(r):
            part = db.get(o.part_id)
            assert part.category == r.component
            if r.component in current:
                assert part.perf_score > current[r.component].perf_score


@pytest.mark.parametrize("scenario", ["gaming", "work", "video_editing"])
def test_every_component_once_and_no_duplicate_options(db, scenario):
    report = build_report(user_profile(), db, scenario)
    assert {r.component for r in report.recommendations} == COMPONENTS
    assert len(report.recommendations) == len(COMPONENTS)
    for r in report.recommendations:
        ids = [o.part_id for o in options(r)]
        assert len(ids) == len(set(ids))
        if r.longevity is not None:
            assert r.best_now is not None
            assert db.get(r.longevity.part_id).perf_score > db.get(r.best_now.part_id).perf_score


def test_ties_within_three_points_are_not_upgrades(db):
    # RTX 3060 (49) vs RX 6600 (48) is a tie, not an upgrade.
    gpu = rec(build_report(user_profile(), db, "gaming"), "gpu")
    assert "rtx_3060_12gb" not in [o.part_id for o in options(gpu)]


# --- GPU note ------------------------------------------------------------------------------


def test_gpu_note_hedges_when_lspci_lists_variants(db):
    gpus = [
        GpuInfo(
            vendor="AMD",
            model="Radeon RX 6600",
            raw_model="Navi 23 [Radeon RX 6600/6600 XT/6600M]",
        )
    ]
    gpu = rec(build_report(user_profile(gpus=gpus), db, "gaming"), "gpu")
    assert "pode ser a versão XT" in gpu.current_note
    assert "RX 6600" in gpu.current_note


def test_gpu_note_has_no_hedge_for_a_single_model(db):
    gpus = [GpuInfo(vendor="AMD", model="Radeon RX 6600", raw_model="Radeon RX 6600")]
    gpu = rec(build_report(user_profile(gpus=gpus), db, "gaming"), "gpu")
    assert "XT" not in gpu.current_note


def test_gpu_with_integrated_adapter_still_uses_the_known_card(db):
    gpus = [
        GpuInfo(vendor="AMD", model="Raphael"),
        GpuInfo(vendor="AMD", model="Radeon RX 6600"),
    ]
    gpu = rec(build_report(user_profile(gpus=gpus), db, "gaming"), "gpu")
    assert "desconhecida" not in gpu.current_note.lower()
    assert gpu.best_now is not None


# --- PSU / BIOS / misc ---------------------------------------------------------------------


def test_psu_without_watts_gives_no_options_and_is_missing(db):
    report = build_report(user_profile(), db, "gaming")
    psu = rec(report, "psu")
    assert options(psu) == []
    assert "psu_watts" in report.missing


def test_psu_with_watts_only_offers_bigger_units(db):
    report = build_report(user_profile(), db, "gaming", psu_watts=550)
    psu = rec(report, "psu")
    assert options(psu)
    assert all(db.psus[o.part_id].watts > 550 for o in options(psu))
    assert "psu_watts" not in report.missing


def test_psu_watts_reaches_gpu_dependencies(db):
    gpu = rec(build_report(user_profile(), db, "gaming", psu_watts=450), "gpu")
    assert any(
        d.kind == "psu" and d.severity == "warn" for o in options(gpu) for d in o.dependencies
    )


def test_bios_warning_dropped_when_board_already_runs_a_cpu_with_same_min_bios(db):
    # Current 5500 needs P4.90 on this board; the 5600 also needs P4.90, so no BIOS update.
    cpu = rec(build_report(user_profile(), db, "gaming"), "cpu")
    by_id = {o.part_id: o for o in options(cpu)}
    assert not any(d.kind == "bios" for d in by_id["ryzen_5_5600"].dependencies)
    # 5700X3D needs P10.01 (newer): the warning stays.
    assert any(
        d.kind == "bios" and "P10.01" in d.message_pt for d in by_id["ryzen_7_5700x3d"].dependencies
    )


def test_ram_matches_current_kit_and_offers_bigger(db):
    ram = rec(build_report(user_profile(), db, "gaming"), "ram")
    assert "16 GB" in ram.current_note
    assert ram.best_now is not None
    assert ram.best_now.part_id == "ddr4_2x16_3200"


def test_ram_current_note_when_layout_checked_claims_equivalence(db):
    ram = rec(build_report(user_profile(), db, "gaming"), "ram")
    assert "equivale ao Kit DDR4 16 GB (2x8 GB) 3200 MT/s" in ram.current_note
    assert "não foram verificados" not in ram.current_note


def test_ram_current_note_without_root_says_layout_unverified(db):
    memory = MemoryInfo(total_gb=15.5, modules=None, speed_mhz=None, channels=None)
    ram = rec(build_report(user_profile(memory=memory), db, "gaming"), "ram")
    note = ram.current_note
    assert "equivale" not in note
    assert "Pentes e velocidade não foram verificados" in note
    assert "rode com root" in note
    assert "referência assumida" in note
    assert "Kit DDR4 16 GB (2x8 GB) 3200 MT/s" in note


def test_ram_current_note_unverified_speed_only(db):
    memory = MemoryInfo(total_gb=15.5, modules=2, speed_mhz=None, channels=None)
    ram = rec(build_report(user_profile(memory=memory), db, "gaming"), "ram")
    assert "A velocidade não foi verificada" in ram.current_note
    assert "equivale" not in ram.current_note


def test_empty_profile_never_raises_and_invents_nothing(db):
    for scenario in ("gaming", "work", "video_editing"):
        report = build_report(empty_profile(), db, scenario)
        assert {r.component for r in report.recommendations} == COMPONENTS
        for r in report.recommendations:
            assert options(r) == []
        assert "cpu.model" in report.missing


def test_scenario_weights_cover_every_scenario_and_component():
    assert set(SCENARIO_WEIGHTS) == {"gaming", "work", "video_editing"}
    for weights in SCENARIO_WEIGHTS.values():
        assert set(weights) == COMPONENTS


def test_low_ram_and_hdd_only_bottlenecks(db):
    profile = user_profile(
        memory=MemoryInfo(total_gb=7.7, modules=1, channels=None),
        storage=[StorageInfo(model="WDC", size_gb=1000.0, kind="hdd")],
    )
    text = " ".join(find_bottlenecks(profile, "gaming"))
    assert "8 GB" in text or "pouca" in text.lower()
    assert "HDD" in text


def test_video_editing_flags_16gb_and_six_cores(db):
    text = " ".join(find_bottlenecks(user_profile(), "video_editing"))
    assert "32 GB" in text
    assert "6 núcleos" in text
    assert find_bottlenecks(user_profile(), "gaming") == []


# --- option filters ------------------------------------------------------------------------

_TIER_ORDER = {"$": 1, "$$": 2, "$$$": 3}
_NO_MATCH = "Nenhuma opção atende aos filtros escolhidos."


def test_filters_default_to_no_filtering(db):
    assert build_report(user_profile(), db, "gaming") == build_report(
        user_profile(), db, "gaming", max_tier=None, gpu_vendor=None, only_compatible=False
    )


@pytest.mark.parametrize("tier", ["$", "$$"])
def test_max_tier_drops_pricier_options_everywhere(db, tier):
    report = build_report(user_profile(), db, "gaming", psu_watts=550, max_tier=tier)
    for r in report.recommendations:
        assert all(_TIER_ORDER[o.price_tier] <= _TIER_ORDER[tier] for o in options(r))


def test_gpu_vendor_only_affects_gpu(db):
    base = build_report(user_profile(), db, "gaming", psu_watts=550)
    nv = build_report(user_profile(), db, "gaming", psu_watts=550, gpu_vendor="nvidia")
    assert all(db.gpus[o.part_id].vendor == "nvidia" for o in options(rec(nv, "gpu")))
    assert options(rec(nv, "gpu"))
    for c in ("cpu", "ram", "storage", "motherboard", "psu"):
        assert rec(nv, c) == rec(base, c)


def test_only_compatible_removes_options_with_blockers(db):
    report = build_report(user_profile(), db, "gaming", psu_watts=550, only_compatible=True)
    for r in report.recommendations:
        for o in options(r):
            assert all(d.severity != "blocker" for d in o.dependencies)


def test_filters_choose_best_now_after_filtering(db):
    base = rec(build_report(user_profile(), db, "gaming", psu_watts=550), "gpu")
    cheap = rec(build_report(user_profile(), db, "gaming", psu_watts=550, max_tier="$"), "gpu")
    kept = {o.part_id for o in options(cheap)}
    assert kept <= {o.part_id for o in options(base)}
    if cheap.best_now is not None:
        assert cheap.best_now.price_tier == "$"


def test_no_option_survives_gets_distinct_note(db):
    # RX 7600 is a "$" card: every NVIDIA upgrade over it is "$$" or more.
    prof = user_profile(gpus=[GpuInfo(vendor="AMD", model="Radeon RX 7600")])
    unfiltered = rec(build_report(prof, db, "gaming", psu_watts=550), "gpu")
    assert options(unfiltered)
    gpu = rec(
        build_report(prof, db, "gaming", psu_watts=550, max_tier="$", gpu_vendor="nvidia"), "gpu"
    )
    assert options(gpu) == [] and gpu.best_now is None
    assert gpu.current_note.endswith(_NO_MATCH)
    assert "claramente melhor" not in gpu.current_note


def test_nothing_better_in_db_keeps_original_note_even_with_filters(db):
    prof = user_profile(gpus=[GpuInfo(vendor="AMD", model="Radeon RX 7800 XT")])
    gpu = rec(build_report(prof, db, "gaming", psu_watts=550, max_tier="$"), "gpu")
    assert "claramente melhor" in gpu.current_note
    assert _NO_MATCH not in gpu.current_note


def test_note_distinct_when_nothing_better_exists_even_with_filters(db):
    report = build_report(empty_profile(), db, "gaming", max_tier="$")
    assert all(_NO_MATCH not in r.current_note for r in report.recommendations)
