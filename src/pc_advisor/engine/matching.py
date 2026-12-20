"""Match detected hardware names (lscpu/lspci/DMI strings) to database parts.

Matching is deliberately strict: after normalization the detected name must be *equal* to a
part's normalized name or to one of its aliases. There is no substring or fuzzy fallback, because
"Radeon RX 6600 XT" containing "rx 6600" must never be taken for an RX 6600. Anything ambiguous
or unknown returns ``None`` and the engine treats that part as unknown.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from pc_advisor.data.loader import Part

#: Vendor/brand tokens that carry no model information.
_NOISE_TOKENS: frozenset[str] = frozenset(
    {
        "amd",
        "ati",
        "nvidia",
        "radeon",
        "geforce",
        "intel",
        "asrock",
        "asus",
        "msi",
        "gigabyte",
        "processor",
        "(r)",
        "(tm)",
    }
)
#: lscpu suffixes such as "6-Core" / "8-core".
_CORE_COUNT_RE = re.compile(r"^\d+-core$")


def normalize_name(name: str) -> str:
    """Lowercase, collapse whitespace and drop vendor/brand and "N-Core Processor" tokens."""
    tokens = name.lower().split()
    kept = [t for t in tokens if t not in _NOISE_TOKENS and not _CORE_COUNT_RE.match(t)]
    return " ".join(kept)


def match_part(name: str | None, parts: Mapping[str, Part]) -> Part | None:
    """Return the single part whose normalized name or alias equals the normalized ``name``.

    Returns ``None`` when ``name`` is empty/``None``, lists several models (contains ``/`` or
    ``[``, like raw ``lspci`` output), matches nothing, or matches more than one part.
    """
    if not name or "/" in name or "[" in name:
        return None
    wanted = normalize_name(name)
    if not wanted:
        return None
    found: dict[str, Part] = {}
    for part in parts.values():
        keys = {normalize_name(part.name), *(normalize_name(a) for a in part.aliases)}
        if wanted in keys:
            found[part.id] = part
    if len(found) != 1:
        return None
    return next(iter(found.values()))
