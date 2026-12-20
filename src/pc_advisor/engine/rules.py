"""Dependency-chain resolution: apply the database ``Rule`` records to one upgrade candidate.

Rules are data, never code: each condition is ``left <op> right|value`` over the fixed path
objects ``candidate``/``cpu``/``gpu``/``board``/``user`` and is compared here with plain Python
operators (no ``eval``/``exec``). Evaluation is three-valued (true/false/unknown) exactly as in
``docs/data-format.md``: a missing value (unknown part, ``null`` field) is *unknown* and never
produces a dependency on its own.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from pc_advisor.data.loader import (
    Condition,
    Cpu,
    Database,
    Gpu,
    Motherboard,
    Part,
    Rule,
    UserContext,
    split_path,
)
from pc_advisor.engine.matching import match_part
from pc_advisor.models import HardwareProfile

DependencyKind = Literal["bios", "motherboard", "psu", "ram", "cooler"]
Severity = Literal["info", "warn", "blocker"]

_SEVERITY_ORDER: dict[str, int] = {"blocker": 0, "warn": 1, "info": 2}
_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
_UNKNOWN_TEXT = "?"
_MAX_DETECTED_NAME = 80

#: The only user-facing text owned by the engine (everything else comes from ``rules.json``).
_UNKNOWN_BOARD_MSG = (
    "Não conheço essa placa-mãe ({model}): ela não está na base, então não consigo conferir "
    "soquete, BIOS, VRM e memória para essa troca. Confira no site do fabricante."
)
_UNDETECTED_BOARD_MODEL = "modelo não detectado"


class Dependency(BaseModel):
    """Something else the user must change/check for a candidate part to work well.

    ``suggest`` holds database part ids that resolve it (from the rule; may be empty).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: DependencyKind
    message_pt: str
    severity: Severity
    suggest: list[str] = []


class _Truth(Enum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


class _Context:
    """Resolved path objects for one evaluation. ``None`` objects are unknown."""

    def __init__(
        self,
        candidate: Part,
        cpu: Cpu | None,
        gpu: Gpu | None,
        board: Motherboard | None,
        user: UserContext,
    ) -> None:
        self.objects: dict[str, BaseModel | None] = {
            "candidate": candidate,
            "cpu": cpu,
            "gpu": gpu,
            "board": board,
            "user": user,
        }
        self.candidate = candidate
        self.cpu = cpu
        self.board = board

    def resolve(self, path: str) -> Any:
        """Value at ``object.field``; ``None`` when the object is unknown or the field missing."""
        try:
            obj_name, field = split_path(path)
        except ValueError:
            return None
        obj = self.objects.get(obj_name)
        # Only declared model fields: never arbitrary attribute access.
        if obj is None or field not in type(obj).model_fields:
            return None
        return getattr(obj, field)


def _compare(op: str, left: Any, right: Any) -> bool:
    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if op == "lt":
        return left < right
    if op == "le":
        return left <= right
    if op == "gt":
        return left > right
    if op == "ge":
        return left >= right
    if op == "in":
        return left in right  # list items or dict keys
    if op == "not_in":
        return left not in right
    if op == "contains":
        return right in left
    if op == "not_contains":
        return right not in left
    raise ValueError(f"unsupported operator {op!r}")  # unreachable: Op is a Literal


def _evaluate(cond: Condition, ctx: _Context) -> _Truth:
    left = ctx.resolve(cond.left)
    if cond.op == "is_null":
        return _Truth.TRUE if left is None else _Truth.FALSE
    if cond.op == "not_null":
        return _Truth.FALSE if left is None else _Truth.TRUE
    right = ctx.resolve(cond.right) if cond.right is not None else cond.value
    if left is None or right is None:
        return _Truth.UNKNOWN
    # Membership only on real containers (a str would silently do substring matching).
    if cond.op in ("in", "not_in") and not isinstance(right, (list, dict)):
        return _Truth.UNKNOWN
    if cond.op in ("contains", "not_contains") and not isinstance(left, list):
        return _Truth.UNKNOWN
    try:
        result = _compare(cond.op, left, right)
    except TypeError:
        # Types are checked at load time; if data still disagrees, refuse to claim anything.
        return _Truth.UNKNOWN
    return _Truth.TRUE if result else _Truth.FALSE


def _format_value(value: Any) -> str:
    if value is None:
        return _UNKNOWN_TEXT
    return str(value)


def _render(message: str, ctx: _Context) -> str:
    """Replace ``{object.field}`` / ``{min_bios}`` by simple regex substitution (no format)."""

    def repl(match: re.Match[str]) -> str:
        token = match.group(1)
        if token == "min_bios":
            # cpu rules: board.cpu_support[candidate.id]; motherboard rules:
            # candidate.cpu_support[cpu.id].
            if isinstance(ctx.candidate, Motherboard):
                support, key = ctx.candidate.cpu_support, ctx.cpu.id if ctx.cpu else None
            else:
                support = ctx.board.cpu_support if ctx.board is not None else None
                key = ctx.candidate.id
            return _format_value(support.get(key) if support and key else None)
        return _format_value(ctx.resolve(token))

    return _PLACEHOLDER_RE.sub(repl, message)


def _uses_board(rule: Rule) -> bool:
    return any(
        split_path(c.left)[0] == "board" or (c.right or "").startswith("board.")
        for c in [*rule.when, *rule.requires]
    )


def _rule_fires(rule: Rule, ctx: _Context) -> bool:
    if any(_evaluate(c, ctx) is not _Truth.TRUE for c in rule.when):
        return False
    if not rule.requires:
        return True
    return any(_evaluate(c, ctx) is _Truth.FALSE for c in rule.requires)


def _single_gpu(profile: HardwareProfile, db: Database) -> Gpu | None:
    """The user's GPU when exactly one distinct DB GPU is recognised (else unknown)."""
    found = {g.id: g for info in profile.gpus if (g := match_part(info.model, db.gpus))}
    return next(iter(found.values())) if len(found) == 1 else None  # type: ignore[return-value]


def _unknown_board_dependency(profile: HardwareProfile) -> Dependency:
    model = (profile.board.model or "").strip()[:_MAX_DETECTED_NAME] or _UNDETECTED_BOARD_MODEL
    # Plain replace on a fixed template: the detected text is inserted literally.
    return Dependency(
        kind="motherboard",
        severity="info",
        message_pt=_UNKNOWN_BOARD_MSG.replace("{model}", model),
    )


def resolve_dependencies(
    profile: HardwareProfile,
    candidate: Part,
    db: Database,
    psu_watts: int | None = None,
) -> list[Dependency]:
    """List what else must change (or be checked) for ``candidate`` to work in the user's PC.

    The user's current CPU/GPU/board are looked up in ``db`` with :func:`match_part`; any that
    is not found is *unknown* and its fields count as ``null``. ``psu_watts`` is the PSU capacity
    the user typed (rule object ``user``). Rules follow ``docs/data-format.md``: ``when`` must be
    all true; then an empty ``requires`` emits a notice, and a non-empty one emits only if some
    condition is false (unknown never emits). If the current board is unknown and some rule for
    this category needs it, an info dependency says the board is not known.

    The result is deterministic, de-duplicated (same kind, severity and text) and ordered by
    severity (blocker, warn, info), then rule order. Never raises for missing profile data.
    """
    cpu = match_part(profile.cpu.model, db.cpus)
    board = match_part(profile.board.model, db.motherboards)
    ctx = _Context(
        candidate=candidate,
        cpu=cpu,  # type: ignore[arg-type]
        gpu=_single_gpu(profile, db),
        board=board,  # type: ignore[arg-type]
        user=UserContext(psu_watts=psu_watts),
    )

    deps: list[Dependency] = []
    board_needed = False
    for rule in db.rules:
        if rule.applies_to != candidate.category:
            continue
        board_needed = board_needed or _uses_board(rule)
        if _rule_fires(rule, ctx):
            deps.append(
                Dependency(
                    kind=rule.kind,
                    severity=rule.severity,
                    message_pt=_render(rule.message_pt, ctx),
                    suggest=list(rule.suggest),
                )
            )
    if board is None and board_needed:
        deps.append(_unknown_board_dependency(profile))

    unique: list[Dependency] = []
    seen: set[tuple[str, str, str]] = set()
    for dep in deps:
        key = (dep.kind, dep.severity, dep.message_pt)
        if key not in seen:
            seen.add(key)
            unique.append(dep)
    # sorted() is stable, so rule order is kept within a severity.
    return sorted(unique, key=lambda d: _SEVERITY_ORDER[d.severity])
