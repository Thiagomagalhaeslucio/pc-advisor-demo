"""Tiered upgrade recommendations per component, for a usage scenario.

For each component the user's current part is looked up in the database (strictly, via
:func:`match_part`). Unknown parts get a "peça desconhecida" note and **no** options: without a
reference nothing can be called an upgrade. Known parts get up to three kinds of options, all
strictly better than the current part (at least :data:`MIN_GAIN` ``perf_score`` points, since
smaller differences are ties per ``docs/data-format.md``, and a higher scenario score):

- ``best_now``: fewest blocking dependencies, then the best scenario gain per price tier;
- ``longevity``: the highest scenario score (``perf_score`` above ``best_now``), even across
  platforms; the board/RAM swap it needs is explained by its Task 5 dependencies;
- ``alternatives``: every other qualifying part, best first.

Scenario weights live in :data:`SCENARIO_WEIGHTS`; nothing here touches the network or the disk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from pc_advisor.data.loader import Cpu, Database, Gpu, Motherboard, Part, Psu, Ram, Storage
from pc_advisor.engine.bottlenecks import find_bottlenecks
from pc_advisor.engine.matching import match_part
from pc_advisor.engine.rules import Dependency, resolve_dependencies
from pc_advisor.models import HardwareProfile

Scenario = Literal["gaming", "work", "video_editing"]
Component = Literal["cpu", "gpu", "ram", "storage", "motherboard", "psu"]
Tier = Literal["$", "$$", "$$$"]
GpuVendor = Literal["amd", "nvidia"]

#: Scenario score = sum(weight * metric). Metrics: ``perf_score`` (games for CPU), ``mt_score``
#: (CPU multi-thread) and ``capacity`` (capacity_gb scaled so the largest part in the category
#: is 100). All on a 0-100 scale.
SCENARIO_WEIGHTS: dict[Scenario, dict[Component, dict[str, float]]] = {
    "gaming": {
        "cpu": {"perf_score": 1.0},
        "gpu": {"perf_score": 1.0},
        "ram": {"perf_score": 1.0},
        "storage": {"perf_score": 1.0},
        "motherboard": {"perf_score": 1.0},
        "psu": {"perf_score": 1.0},
    },
    "work": {
        "cpu": {"perf_score": 0.5, "mt_score": 0.5},
        "gpu": {"perf_score": 1.0},
        "ram": {"perf_score": 0.7, "capacity": 0.3},
        "storage": {"perf_score": 0.7, "capacity": 0.3},
        "motherboard": {"perf_score": 1.0},
        "psu": {"perf_score": 1.0},
    },
    "video_editing": {
        "cpu": {"perf_score": 0.2, "mt_score": 0.8},
        "gpu": {"perf_score": 1.0},
        "ram": {"perf_score": 0.4, "capacity": 0.6},
        "storage": {"perf_score": 0.5, "capacity": 0.5},
        "motherboard": {"perf_score": 1.0},
        "psu": {"perf_score": 1.0},
    },
}

#: Order of the recommendations in the report (most impactful first).
SCENARIO_PRIORITY: dict[Scenario, tuple[Component, ...]] = {
    "gaming": ("gpu", "cpu", "ram", "storage", "psu", "motherboard"),
    "work": ("cpu", "ram", "storage", "gpu", "motherboard", "psu"),
    "video_editing": ("cpu", "ram", "gpu", "storage", "motherboard", "psu"),
}

#: ``perf_score`` differences below this are ties, not upgrades.
MIN_GAIN = 3

_TIER_COST: dict[str, int] = {"$": 1, "$$": 2, "$$$": 3}
_SCENARIO_LABEL: dict[Scenario, str] = {
    "gaming": "em jogos",
    "work": "em trabalho",
    "video_editing": "em edição de vídeo",
}
_VRM_PT: dict[str, str] = {"weak": "fraco", "ok": "médio", "strong": "forte"}
_MAX_DETECTED_NAME = 80
_BIOS_RE = re.compile(r"^([A-Za-z]*)(\d+(?:\.\d+)*)$")

_UNKNOWN_NOTE = (
    'Peça desconhecida: "{name}" não está na base, então não há como comparar nem sugerir '
    "troca com segurança."
)
_NO_MATCH_NOTE = " Nenhuma opção atende aos filtros escolhidos."
_UNDETECTED_NOTE = (
    "Peça desconhecida: {what} não foi detectado, então não há como comparar nem sugerir troca."
)
_GPU_VARIANT_HEDGE = (
    ' A detecção lista vários modelos com o mesmo id ("{raw}"): pode ser a versão XT, que a '
    "base não diferencia; confira o ganho real."
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Option(_Model):
    """One upgrade option and what else it needs (Task 5 dependencies)."""

    part_id: str
    name: str
    price_tier: str
    expected_gain: str
    dependencies: list[Dependency]


class Recommendation(_Model):
    """Options for one component. No options when the current part is unknown."""

    component: Component
    current_note: str
    best_now: Option | None
    longevity: Option | None
    alternatives: list[Option]


class Report(_Model):
    """Full report: recommendations in scenario order, bottlenecks and missing data."""

    db_updated: date
    scenario: Scenario
    recommendations: list[Recommendation]
    bottlenecks: list[str]
    missing: list[str]


@dataclass(frozen=True)
class _Reference:
    """What the options are compared against (a DB part, or the typed-in PSU)."""

    perf_score: int
    score: float
    note: str


@dataclass(frozen=True)
class _Candidate:
    part: Part
    score: float
    gain_per_tier: float
    blockers: int
    dependencies: list[Dependency]


# --- helpers -------------------------------------------------------------------------------


def _clip(text: str) -> str:
    return text.strip()[:_MAX_DETECTED_NAME]


def _unknown(name: str | None, what: str) -> str:
    name = _clip(name or "")
    if not name:
        return _UNDETECTED_NOTE.replace("{what}", what)
    # Plain replace on a fixed template: the detected text is inserted literally.
    return _UNKNOWN_NOTE.replace("{name}", name)


def _score(part: Part, component: Component, scenario: Scenario, db: Database) -> float:
    total = 0.0
    for metric, weight in SCENARIO_WEIGHTS[scenario][component].items():
        if metric == "capacity":
            biggest = max(p.capacity_gb for p in db.group(component).values())  # type: ignore[attr-defined]
            value = part.capacity_gb / biggest * 100  # type: ignore[attr-defined]
        else:
            value = getattr(part, metric)
        total += weight * value
    return total


def _bios_version(text: str | None) -> tuple[str, tuple[int, ...]] | None:
    m = _BIOS_RE.match((text or "").strip())
    if not m:
        return None
    return m.group(1).upper(), tuple(int(x) for x in m.group(2).split("."))


def _bios_already_ok(candidate: Part, profile: HardwareProfile, db: Database) -> bool:
    """True when the board already runs a CPU whose minimum BIOS is >= the candidate's.

    The current CPU works, so the installed BIOS is at least its minimum version; a candidate
    with the same or an older minimum needs no update.
    """
    board = match_part(profile.board.model, db.motherboards)
    current = match_part(profile.cpu.model, db.cpus)
    if not isinstance(board, Motherboard) or current is None or not board.cpu_support:
        return False
    cand_v = _bios_version(board.cpu_support.get(candidate.id))
    cur_v = _bios_version(board.cpu_support.get(current.id))
    if cand_v is None or cur_v is None or cand_v[0] != cur_v[0]:
        return False
    return cand_v[1] <= cur_v[1]


def _dependencies(
    profile: HardwareProfile, part: Part, db: Database, psu_watts: int | None
) -> list[Dependency]:
    deps = resolve_dependencies(profile, part, db, psu_watts=psu_watts)
    if isinstance(part, Cpu) and _bios_already_ok(part, profile, db):
        deps = [d for d in deps if d.kind != "bios"]
    return deps


def _expected_gain(
    part: Part, ref: _Reference, score: float, scenario: Scenario, psu_watts: int | None
) -> str:
    def pct() -> str:
        if ref.score <= 0:
            return ""
        gain = round((score - ref.score) / ref.score * 100)
        return f"≈ +{gain}%"

    if isinstance(part, Cpu):
        return (
            f"{pct()} {_SCENARIO_LABEL[scenario]} (índice {ref.score:.0f} → {score:.0f}); "
            f"{part.cores} núcleos/{part.threads} threads"
        )
    if isinstance(part, Gpu):
        return (
            f"{pct()} em desempenho gráfico (índice {ref.score:.0f} → {score:.0f}); "
            f"{part.vram_gb} GB de VRAM"
        )
    if isinstance(part, Ram):
        per_module = part.capacity_gb // part.modules
        return (
            f"{part.capacity_gb} GB ({part.modules}x{per_module} GB) {part.ram_type} "
            f"{part.speed_mts} MT/s"
        )
    if isinstance(part, Storage):
        bus = f"NVMe PCIe {part.pcie_gen}.0" if part.interface == "nvme" else "SATA"
        return f"{part.capacity_gb} GB, {bus}"
    if isinstance(part, Motherboard):
        max_ram = f", até {part.max_ram_gb} GB de RAM" if part.max_ram_gb else ""
        return (
            f"chipset {part.chipset}, VRM {_VRM_PT[part.vrm]}, {part.ram_slots} slots "
            f"{part.ram_type}{max_ram}"
        )
    if isinstance(part, Psu):
        current = f" (atual: {psu_watts} W)" if psu_watts is not None else ""
        return f"{part.watts} W {part.efficiency}{current}"
    return ""  # unreachable: every category is handled above


def _option(cand: _Candidate, ref: _Reference, scenario: Scenario, psu_watts: int | None) -> Option:
    part = cand.part
    return Option(
        part_id=part.id,
        name=part.name,
        price_tier=part.price_tier,
        expected_gain=_expected_gain(part, ref, cand.score, scenario, psu_watts),
        dependencies=cand.dependencies,
    )


# --- current part per component ------------------------------------------------------------


def _known(
    part: Part, component: Component, scenario: Scenario, db: Database, note: str
) -> _Reference:
    return _Reference(
        perf_score=part.perf_score,
        score=_score(part, component, scenario, db),
        note=note,
    )


def _current_simple(
    name: str | None, component: Component, what: str, scenario: Scenario, db: Database
) -> _Reference | str:
    part = match_part(name, db.group(component))
    if part is None:
        return _unknown(name, what)
    return _known(part, component, scenario, db, f"Atual: {part.name}.")


def _current_gpu(profile: HardwareProfile, scenario: Scenario, db: Database) -> _Reference | str:
    found = {}
    for info in profile.gpus:
        part = match_part(info.model, db.gpus)
        if part is not None:
            found.setdefault(part.id, (part, info))
    if len(found) > 1:
        return (
            "Peça desconhecida: mais de uma placa de vídeo da base foi reconhecida, então não dá "
            "para saber qual comparar."
        )
    if not found:
        name = profile.gpus[0].model if profile.gpus else None
        return _unknown(name, "o modelo da placa de vídeo")
    part, info = next(iter(found.values()))
    note = f"Atual: {part.name}."
    if info.raw_model and "/" in info.raw_model:
        note += _GPU_VARIANT_HEDGE.replace("{raw}", _clip(info.raw_model))
    return _known(part, "gpu", scenario, db, note)


def _ram_type(profile: HardwareProfile, db: Database) -> str | None:
    board = match_part(profile.board.model, db.motherboards)
    if isinstance(board, Motherboard):
        return board.ram_type
    cpu = match_part(profile.cpu.model, db.cpus)
    if isinstance(cpu, Cpu) and len(cpu.ram_types) == 1:
        return cpu.ram_types[0]
    return None


def _current_ram(profile: HardwareProfile, scenario: Scenario, db: Database) -> _Reference | str:
    mem = profile.memory
    if mem.total_gb is None:
        return _UNDETECTED_NOTE.replace("{what}", "o total de memória")
    layout = ""
    if mem.modules is not None:
        layout += f" em {mem.modules} pente(s)"
    if mem.speed_mhz is not None:
        layout += f" a {mem.speed_mhz} MT/s"
    ram_type = _ram_type(profile, db)
    if ram_type is None:
        return (
            f"Peça desconhecida: {mem.total_gb:g} GB{layout} detectados, mas não deu para saber se é DDR4 ou "
            "DDR5 (placa e processador fora da base)."
        )
    # The OS reports a bit less than the installed size (16 GB -> ~15.5 GB).
    kits = [
        k
        for k in db.ram.values()
        if k.ram_type == ram_type
        and k.capacity_gb * 0.9 <= mem.total_gb <= k.capacity_gb + 0.5
        and (mem.modules is None or k.modules == mem.modules)
    ]
    same_speed = [k for k in kits if k.speed_mts == mem.speed_mhz]
    kits = same_speed or kits
    detected = f"{mem.total_gb:g} GB {ram_type}{layout}"
    if len(kits) != 1:
        return _unknown(detected, "a memória")
    kit = kits[0]
    if mem.modules is None or mem.speed_mhz is None:
        if mem.modules is None and mem.speed_mhz is None:
            unchecked = "Pentes e velocidade não foram verificados"
        elif mem.modules is None:
            unchecked = "Os pentes não foram verificados"
        else:
            unchecked = "A velocidade não foi verificada"
        note = (
            f"Atual: {detected}. {unchecked} (rode com root "
            f"para ler); o {kit.name} é só uma referência assumida, não confirmada."
        )
    else:
        note = f"Atual: {detected} (equivale ao {kit.name})."
    return _known(kit, "ram", scenario, db, note)


def _current_storage(
    profile: HardwareProfile, scenario: Scenario, db: Database
) -> _Reference | str:
    matched = [p for d in profile.storage if (p := match_part(d.model, db.storage)) is not None]
    if not matched:
        name = profile.storage[0].model if profile.storage else None
        return _unknown(name, "o modelo do SSD/HD")
    best = max(matched, key=lambda p: (p.perf_score, p.id))
    return _known(best, "storage", scenario, db, f"Atual: {best.name}.")


def _current_psu(psu_watts: int | None, scenario: Scenario, db: Database) -> _Reference | str:
    if psu_watts is None:
        return (
            "Fonte não detectada automaticamente: informe a potência (W) da fonte para avaliar "
            "trocas e a folga para a placa de vídeo."
        )
    note = f"Atual: fonte de {psu_watts} W (informada por você)."
    below = [p for p in db.psus.values() if p.watts <= psu_watts]
    if not below:
        return _Reference(perf_score=0, score=0.0, note=note)
    ref = max(below, key=lambda p: (p.watts, p.perf_score))
    return _Reference(perf_score=ref.perf_score, score=_score(ref, "psu", scenario, db), note=note)


def _reference(
    component: Component,
    profile: HardwareProfile,
    scenario: Scenario,
    db: Database,
    psu_watts: int | None,
) -> _Reference | str:
    if component == "cpu":
        return _current_simple(profile.cpu.model, "cpu", "o modelo do processador", scenario, db)
    if component == "gpu":
        return _current_gpu(profile, scenario, db)
    if component == "ram":
        return _current_ram(profile, scenario, db)
    if component == "storage":
        return _current_storage(profile, scenario, db)
    if component == "motherboard":
        return _current_simple(
            profile.board.model, "motherboard", "o modelo da placa-mãe", scenario, db
        )
    return _current_psu(psu_watts, scenario, db)


# --- selection -----------------------------------------------------------------------------


def _recommend(
    component: Component,
    profile: HardwareProfile,
    db: Database,
    scenario: Scenario,
    psu_watts: int | None,
    max_tier: Tier | None = None,
    gpu_vendor: GpuVendor | None = None,
    only_compatible: bool = False,
) -> Recommendation:
    ref = _reference(component, profile, scenario, db, psu_watts)
    if isinstance(ref, str):
        return Recommendation(
            component=component, current_note=ref, best_now=None, longevity=None, alternatives=[]
        )

    cands: list[_Candidate] = []
    for part in db.group(component).values():
        if isinstance(part, Psu) and psu_watts is not None and part.watts <= psu_watts:
            continue
        score = _score(part, component, scenario, db)
        if part.perf_score - ref.perf_score < MIN_GAIN or score <= ref.score:
            continue
        deps = _dependencies(profile, part, db, psu_watts)
        cands.append(
            _Candidate(
                part=part,
                score=score,
                gain_per_tier=(score - ref.score) / _TIER_COST[part.price_tier],
                blockers=sum(d.severity == "blocker" for d in deps),
                dependencies=deps,
            )
        )
    if not cands:
        return Recommendation(
            component=component,
            current_note=ref.note + " Não há na base opção claramente melhor.",
            best_now=None,
            longevity=None,
            alternatives=[],
        )

    qualifying = cands
    cands = [
        c
        for c in cands
        if (max_tier is None or _TIER_COST[c.part.price_tier] <= _TIER_COST[max_tier])
        and (gpu_vendor is None or not isinstance(c.part, Gpu) or c.part.vendor == gpu_vendor)
        and (not only_compatible or c.blockers == 0)
    ]
    if qualifying and not cands:
        return Recommendation(
            component=component,
            current_note=ref.note + _NO_MATCH_NOTE,
            best_now=None,
            longevity=None,
            alternatives=[],
        )

    best = min(cands, key=lambda c: (c.blockers, -c.gain_per_tier, -c.score, c.part.id))
    pool = [
        c
        for c in cands
        if c is not best and c.part.perf_score > best.part.perf_score and c.score > best.score
    ]
    longevity = min(pool, key=lambda c: (-c.score, c.blockers, c.part.id)) if pool else None
    rest = sorted(
        (c for c in cands if c is not best and c is not longevity),
        key=lambda c: (-c.score, c.part.id),
    )
    return Recommendation(
        component=component,
        current_note=ref.note,
        best_now=_option(best, ref, scenario, psu_watts),
        longevity=_option(longevity, ref, scenario, psu_watts) if longevity else None,
        alternatives=[_option(c, ref, scenario, psu_watts) for c in rest],
    )


def build_report(
    profile: HardwareProfile,
    db: Database,
    scenario: Scenario,
    psu_watts: int | None = None,
    *,
    max_tier: Tier | None = None,
    gpu_vendor: GpuVendor | None = None,
    only_compatible: bool = False,
) -> Report:
    """Recommendations for every component (in scenario priority order) plus bottlenecks.

    ``psu_watts`` is the PSU capacity typed by the user; without it the PSU gets no options and
    ``"psu_watts"`` is added to ``missing``. The optional filters (``max_tier``: highest price tier
    kept; ``gpu_vendor``: GPU brand, GPUs only; ``only_compatible``: drop options with a
    blocker) apply to all candidates *before* best/longevity/alternatives are chosen. Never raises for missing profile data.
    """
    missing = list(profile.missing)
    if psu_watts is None:
        missing.append("psu_watts")
    return Report(
        db_updated=db.updated,
        scenario=scenario,
        recommendations=[
            _recommend(c, profile, db, scenario, psu_watts, max_tier, gpu_vendor, only_compatible)
            for c in SCENARIO_PRIORITY[scenario]
        ],
        bottlenecks=find_bottlenecks(profile, scenario),
        missing=missing,
    )
