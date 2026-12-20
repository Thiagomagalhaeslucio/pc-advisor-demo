"""Bottleneck warnings derived only from the detected profile (no database guesses).

Every warning needs the data that proves it: an unknown value (``None``) never produces a claim.
In particular, ``memory.channels`` is ``None`` when the collector could not verify the channel
layout, and then nothing is said about channels.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pc_advisor.models import HardwareProfile

if TYPE_CHECKING:
    from pc_advisor.engine.recommend import Scenario

#: Below this many GB (as reported by the OS) the PC has less than 16 GB installed.
_LOW_RAM_GB = 14.0
#: Below this many GB the PC has less than 32 GB installed.
_EDITING_RAM_GB = 30.0
_EDITING_MIN_CORES = 8


def _gb(value: float) -> str:
    return f"{value:g} GB"


def find_bottlenecks(profile: HardwareProfile, scenario: Scenario) -> list[str]:
    """Short Portuguese warnings about what limits this PC in ``scenario``."""
    out: list[str] = []
    mem = profile.memory

    if mem.channels == 1:
        out.append(
            "Memória em canal único: só um canal de memória está em uso. Usar 2 pentes iguais "
            "(dual channel) costuma dar um ganho grande em jogos e em tarefas pesadas, sem trocar "
            "mais nada."
        )

    if mem.total_gb is not None:
        if mem.total_gb < _LOW_RAM_GB:
            out.append(
                f"Pouca RAM ({_gb(mem.total_gb)}): com menos de 16 GB o sistema passa a usar o "
                "disco como memória e tudo fica mais lento. 16 GB é o mínimo hoje; 32 GB dá folga."
            )
        elif scenario == "video_editing" and mem.total_gb < _EDITING_RAM_GB:
            out.append(
                f"Para edição de vídeo, {_gb(mem.total_gb)} de RAM é pouco: linhas do tempo "
                "longas e 4K costumam precisar de 32 GB ou mais."
            )

    if profile.storage and all(d.kind == "hdd" for d in profile.storage):
        out.append(
            "Só há HDD (disco mecânico): um SSD deixa o sistema, os programas e o carregamento "
            "dos jogos muito mais rápidos."
        )

    cores = profile.cpu.cores
    if scenario == "video_editing" and cores is not None and cores < _EDITING_MIN_CORES:
        out.append(
            f"Para edição de vídeo, {cores} núcleos limitam a renderização e a exportação: "
            "processadores de 8 núcleos ou mais terminam bem antes."
        )
    return out
