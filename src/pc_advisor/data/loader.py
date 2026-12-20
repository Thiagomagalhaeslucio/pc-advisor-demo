"""Strict loader for the curated parts database.

The database is a set of JSON files (see ``docs/data-format.md``). Every file is validated with
pydantic models that forbid unknown fields; cross-references (rule suggestions, ids used in rule
conditions, board CPU-support lists) are checked after all files are read. Nothing in here
executes data: rule conditions are plain records over a fixed set of paths and operators that the
rules engine compares, never evaluates as code.
"""

from __future__ import annotations

import json
import re
import types
from datetime import date
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, NamedTuple, Union, get_args, get_origin

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

#: Repository ``data/`` directory. Resolved from this file's location
#: (``src/pc_advisor/data/loader.py`` -> repo root), so it works for an editable install or a
#: source checkout. A packaged install must pass its own directory to :func:`load_database`.
DEFAULT_DATA_DIR: Path = Path(__file__).resolve().parents[3] / "data"

PART_FILES: dict[str, str] = {
    "cpu": "cpus.json",
    "gpu": "gpus.json",
    "ram": "ram.json",
    "storage": "storage.json",
    "motherboard": "motherboards.json",
    "psu": "psus.json",
}
RULES_FILE = "rules.json"
META_FILE = "meta.json"

Category = Literal["cpu", "gpu", "ram", "storage", "motherboard", "psu"]
Socket = Literal["AM4", "AM5"]
RamType = Literal["DDR4", "DDR5"]
PriceTier = Literal["$", "$$", "$$$"]
Tag = Literal[
    "baseline",  # the user's current/reference part or a generic reference entry
    "budget",
    "mainstream",
    "high_end",
    "gaming",
    "productivity",
    "longevity",
    "x3d",
    "ray_tracing",
    "efficient",
]
Score = Annotated[int, Field(ge=0, le=100)]
PartId = Annotated[str, Field(pattern=r"^[a-z0-9_]+$", min_length=1, max_length=64)]


class DatabaseError(Exception):
    """Raised when a database file is missing, malformed or inconsistent."""


class _Strict(BaseModel):
    # strict=True: no coercion ("55" is not an int, "yes" is not a bool, 65.0 is not an int).
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


# --- parts ---------------------------------------------------------------------------------


class Part(_Strict):
    """Fields shared by every part. ``perf_score`` is relative within the same category."""

    category: ClassVar[Category]

    id: PartId
    name: str = Field(min_length=1)
    perf_score: Score
    price_tier: PriceTier
    tags: list[Tag]
    aliases: list[Annotated[str, Field(pattern=r"^[a-z0-9 .+\-/]+$")]] = []


class Cpu(Part):
    """Desktop processor."""

    category: ClassVar[Category] = "cpu"

    socket: Socket
    cores: Annotated[int, Field(ge=1)]
    threads: Annotated[int, Field(ge=1)]
    tdp_w: Annotated[int, Field(ge=1)]
    ram_types: list[RamType] = Field(min_length=1)
    pcie_gen: Annotated[int, Field(ge=3, le=5)]
    cooler_included: bool | None
    min_bios: str | None
    mt_score: Score


class Gpu(Part):
    """Graphics card. ``min_psu_w`` is the vendor's recommended/required system PSU."""

    category: ClassVar[Category] = "gpu"

    vendor: Literal["amd", "nvidia"]
    tdp_w: Annotated[int, Field(ge=1)]
    vram_gb: Annotated[int, Field(ge=1)]
    min_psu_w: Annotated[int, Field(ge=100)]


class Ram(Part):
    """Memory kit (all modules together)."""

    category: ClassVar[Category] = "ram"

    ram_type: RamType
    capacity_gb: Annotated[int, Field(ge=1)]
    modules: Annotated[int, Field(ge=1, le=8)]
    speed_mts: Annotated[int, Field(ge=1000)]


class Storage(Part):
    """SSD. ``pcie_gen`` is required for NVMe and must be null for SATA."""

    category: ClassVar[Category] = "storage"

    interface: Literal["nvme", "sata"]
    pcie_gen: Annotated[int, Field(ge=3, le=5)] | None
    capacity_gb: Annotated[int, Field(ge=1)]

    @model_validator(mode="after")
    def _gen_matches_interface(self) -> Storage:
        if (self.interface == "nvme") != (self.pcie_gen is not None):
            raise ValueError("pcie_gen must be set for nvme and null for sata")
        return self


class Motherboard(Part):
    """Motherboard. ``cpu_support`` maps CPU id -> minimum board BIOS version (vendor list);
    ``null`` means the list was not curated for this board."""

    category: ClassVar[Category] = "motherboard"

    socket: Socket
    chipset: str = Field(min_length=1)
    vrm: Literal["weak", "ok", "strong"]
    ram_type: RamType
    ram_slots: Annotated[int, Field(ge=1, le=8)]
    max_ram_gb: Annotated[int, Field(ge=1)] | None
    max_cpu_tdp_w: Annotated[int, Field(ge=1)] | None
    m2_pcie_gen: Annotated[int, Field(ge=3, le=5)] | None
    cpu_support: dict[PartId, str] | None


class Psu(Part):
    """Power supply."""

    category: ClassVar[Category] = "psu"

    watts: Annotated[int, Field(ge=100)]
    efficiency: Literal["80+ Bronze", "80+ Gold"]


PART_MODELS: dict[Category, type[Part]] = {
    "cpu": Cpu,
    "gpu": Gpu,
    "ram": Ram,
    "storage": Storage,
    "motherboard": Motherboard,
    "psu": Psu,
}


class UserContext(_Strict):
    """Values the user types in the app (rule path object ``user``)."""

    psu_watts: int | None = None


# --- rules ---------------------------------------------------------------------------------

Op = Literal[
    "eq",
    "ne",
    "lt",
    "le",
    "gt",
    "ge",
    "in",
    "not_in",
    "contains",
    "not_contains",
    "is_null",
    "not_null",
]
UNARY_OPS: frozenset[str] = frozenset({"is_null", "not_null"})
ORDER_OPS: frozenset[str] = frozenset({"lt", "le", "gt", "ge"})

#: Rule path objects. ``candidate`` is the part being evaluated (its model depends on
#: ``Rule.applies_to``); ``cpu``/``gpu``/``board`` are the user's current parts looked up in the
#: database (``None`` when unknown); ``user`` holds typed-in values.
PATH_OBJECTS: dict[str, type[BaseModel] | None] = {
    "candidate": None,
    "cpu": Cpu,
    "gpu": Gpu,
    "board": Motherboard,
    "user": UserContext,
}
_PATH_RE = re.compile(r"^([a-z]+)\.([a-z0-9_]+)$")
_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
#: Extra message placeholder: ``board.cpu_support[candidate.id]``.
SPECIAL_PLACEHOLDERS: frozenset[str] = frozenset({"min_bios"})

Scalar = str | int | bool


def split_path(path: str) -> tuple[str, str]:
    """Split ``"object.field"`` into its two parts (raises ``ValueError`` if malformed)."""
    m = _PATH_RE.match(path)
    if not m or m.group(1) not in PATH_OBJECTS:
        raise ValueError(f"bad path {path!r}; expected one of {sorted(PATH_OBJECTS)} + '.field'")
    return m.group(1), m.group(2)


def _strip_optional(annotation: Any) -> Any:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return _strip_optional(args[0])
    if origin is Annotated:
        return _strip_optional(get_args(annotation)[0])
    return annotation


class FieldType(NamedTuple):
    """Type of a rule path target.

    ``kind`` is ``num``/``str``/``bool``/``list``/``dict``; ``choices`` are the allowed values of a
    Literal scalar (``None`` = free). For ``list`` fields ``item_kind``/``item_choices`` describe
    the items; for ``dict`` fields they describe the keys.
    """

    kind: str
    choices: tuple[Any, ...] | None = None
    item_kind: str | None = None
    item_choices: tuple[Any, ...] | None = None


def _field_kind(annotation: Any) -> FieldType:
    """Classify a model field annotation into a :class:`FieldType`."""
    ann = _strip_optional(annotation)
    origin = get_origin(ann)
    if origin is Literal:
        return FieldType("str", tuple(get_args(ann)))
    if origin in (list, dict):
        item = _field_kind(get_args(ann)[0])
        if item.kind not in ("str", "num", "bool"):
            raise ValueError(f"unsupported container item type {annotation!r}")
        return FieldType("list" if origin is list else "dict", None, item.kind, item.choices)
    if ann is bool:
        return FieldType("bool")
    if ann in (int, float):
        return FieldType("num")
    if ann is str:
        return FieldType("str")
    raise ValueError(f"unsupported field type {annotation!r}")


def _same_choices(a: tuple[Any, ...] | None, b: tuple[Any, ...] | None) -> bool:
    return (a is None and b is None) or (a is not None and b is not None and set(a) == set(b))


def _value_kind(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "num"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    return "other"


class Condition(_Strict):
    """``left <op> right`` where ``right`` is another path, or ``left <op> value`` (literal).

    ``is_null``/``not_null`` take neither ``right`` nor ``value``.
    """

    left: str
    op: Op
    right: str | None = None
    value: Scalar | list[Scalar] | None = None

    @model_validator(mode="after")
    def _shape(self) -> Condition:
        split_path(self.left)
        has_right = self.right is not None
        has_value = "value" in self.model_fields_set
        if self.op in UNARY_OPS:
            if has_right or has_value:
                raise ValueError(f"op {self.op!r} takes no 'right'/'value'")
        else:
            if has_right == has_value:
                raise ValueError(f"op {self.op!r} needs exactly one of 'right' or 'value'")
            if has_value and self.value is None:
                raise ValueError("'value' must not be null (use is_null/not_null)")
            if has_right:
                split_path(self.right)  # type: ignore[arg-type]
        return self


class Rule(_Strict):
    """Declarative compatibility/dependency rule. Semantics in ``docs/data-format.md``."""

    id: PartId
    applies_to: Category
    when: list[Condition] = []
    requires: list[Condition] = []
    kind: Literal["bios", "motherboard", "psu", "ram", "cooler"]
    severity: Literal["info", "warn", "blocker"]
    message_pt: str = Field(min_length=1)
    suggest: list[PartId] = []

    def path_model(self, obj: str) -> type[BaseModel]:
        """Model class behind a path object for this rule (``candidate`` -> applies_to)."""
        model = PATH_OBJECTS[obj]
        return PART_MODELS[self.applies_to] if model is None else model

    def field_kind(self, path: str) -> FieldType:
        """Kind of the field a path points to; ``ValueError`` if the field does not exist."""
        obj, field = split_path(path)
        model = self.path_model(obj)
        info = model.model_fields.get(field)
        if info is None:
            raise ValueError(f"unknown field {field!r} for {obj!r} ({model.__name__})")
        return _field_kind(info.annotation)

    @property
    def placeholders(self) -> list[str]:
        """Placeholder names used in ``message_pt`` (``{candidate.name}``, ``{min_bios}``...)."""
        return _PLACEHOLDER_RE.findall(self.message_pt)

    @model_validator(mode="after")
    def _types(self) -> Rule:
        for cond in [*self.when, *self.requires]:
            self._check_condition(cond)
        for token in self.placeholders:
            if token in SPECIAL_PLACEHOLDERS:
                if self.applies_to not in ("cpu", "motherboard"):
                    raise ValueError(
                        f"placeholder {{{token}}} is only valid in cpu and motherboard rules"
                    )
                continue
            try:
                kind = self.field_kind(token).kind
            except ValueError as exc:
                raise ValueError(f"bad message placeholder {{{token}}}: {exc}") from None
            if kind not in ("str", "num", "bool"):
                raise ValueError(f"message placeholder {{{token}}} must be a scalar field")
        return self

    def _check_condition(self, c: Condition) -> None:
        left = self.field_kind(c.left)
        if c.op in UNARY_OPS:
            return
        where = f"condition {c.left} {c.op}"
        right = self.field_kind(c.right) if c.right is not None else None
        literal = c.value if right is None else None

        def check_literal(value: Any, kind: str | None, choices: tuple[Any, ...] | None) -> None:
            if _value_kind(value) != kind:
                raise ValueError(f"{where}: {value!r} has the wrong type (expected {kind})")
            if choices is not None and value not in choices:
                raise ValueError(f"{where}: {value!r} not in allowed values {choices}")

        if c.op in ("eq", "ne"):
            if left.kind not in ("str", "num", "bool"):
                raise ValueError(f"{where}: needs two scalars of the same type")
            if right is not None:
                if right.kind != left.kind or not _same_choices(left.choices, right.choices):
                    raise ValueError(f"{where} {c.right}: sides have different types/choices")
            else:
                check_literal(literal, left.kind, left.choices)
        elif c.op in ORDER_OPS:
            right_kind = right.kind if right is not None else _value_kind(literal)
            if left.kind != "num" or right_kind != "num":
                raise ValueError(f"{where}: needs two numbers")
        elif c.op in ("in", "not_in"):
            if left.kind not in ("str", "num"):
                raise ValueError(f"{where}: left side must be a scalar")
            if right is not None:
                if right.kind not in ("list", "dict"):
                    raise ValueError(f"{where}: right side must be a list/dict field")
                if right.item_kind != left.kind or not _same_choices(
                    left.choices, right.item_choices
                ):
                    raise ValueError(f"{where} {c.right}: item type/choices differ from left")
            else:
                if not isinstance(literal, list) or not literal:
                    raise ValueError(f"{where}: 'value' must be a non-empty list")
                for item in literal:
                    check_literal(item, left.kind, left.choices)
        elif c.op in ("contains", "not_contains"):
            if left.kind != "list":
                raise ValueError(f"{where}: needs a list field on the left")
            if right is not None:
                if right.kind != left.item_kind or not _same_choices(
                    right.choices, left.item_choices
                ):
                    raise ValueError(f"{where} {c.right}: type/choices differ from list items")
            else:
                check_literal(literal, left.item_kind, left.item_choices)


class Meta(_Strict):
    """Content of ``meta.json``."""

    updated: date
    sources: str = Field(min_length=1)

    @field_validator("updated", mode="before")
    @classmethod
    def _iso_date(cls, value: Any) -> date:
        # JSON has no date type: accept only an ISO "YYYY-MM-DD" string (strict mode otherwise
        # refuses strings for ``date``).
        if not isinstance(value, str):
            # pydantic only turns ValueError into a ValidationError, so not TypeError here.
            raise ValueError("updated must be an ISO date string YYYY-MM-DD")  # noqa: TRY004
        return date.fromisoformat(value)


class Database(_Strict):
    """Validated database. Part dicts are keyed by id; ids are unique across all files."""

    cpus: dict[str, Cpu]
    gpus: dict[str, Gpu]
    ram: dict[str, Ram]
    storage: dict[str, Storage]
    motherboards: dict[str, Motherboard]
    psus: dict[str, Psu]
    rules: list[Rule]
    updated: date
    sources: str

    def group(self, category: Category) -> dict[str, Part]:
        """Parts of one category, keyed by id."""
        return {
            "cpu": self.cpus,
            "gpu": self.gpus,
            "ram": self.ram,
            "storage": self.storage,
            "motherboard": self.motherboards,
            "psu": self.psus,
        }[category]  # type: ignore[return-value]

    def get(self, part_id: str) -> Part | None:
        """Find a part by id in any category."""
        for category in PART_FILES:
            part = self.group(category).get(part_id)  # type: ignore[arg-type]
            if part is not None:
                return part
        return None


# --- loading -------------------------------------------------------------------------------


def _read_json(data_dir: Path, name: str) -> Any:
    path = data_dir / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise DatabaseError(f"{name}: file not found in {data_dir}") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatabaseError(f"{name}: cannot read JSON: {exc}") from None


def _describe(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err["loc"]) or "(root)"
        detail = f"{loc}: {err['msg']}"
        if not isinstance(err.get("input"), (dict, list)):
            detail += f" (got {err.get('input')!r})"
        parts.append(detail)
    return "; ".join(parts)


def _label(item: Any, index: int) -> str:
    if isinstance(item, dict) and isinstance(item.get("id"), str):
        return f"id '{item['id']}'"
    return f"entry #{index}"


def _load_list(data_dir: Path, name: str, model: type[BaseModel]) -> list[Any]:
    raw = _read_json(data_dir, name)
    if not isinstance(raw, list):
        raise DatabaseError(f"{name}: top level must be a JSON list")
    out = []
    for i, item in enumerate(raw):
        try:
            out.append(model.model_validate(item))
        except ValidationError as exc:
            raise DatabaseError(f"{name}: {_label(item, i)}: {_describe(exc)}") from None
    return out


def _check_refs(groups: dict[str, dict[str, Part]], rules: list[Rule]) -> None:
    category_of = {pid: cat for cat, parts in groups.items() for pid in parts}

    boards_file = PART_FILES["motherboard"]
    for board in groups["motherboard"].values():
        support = board.cpu_support  # type: ignore[attr-defined]
        if support is None:
            continue
        for cpu_id in support:
            cpu = groups["cpu"].get(cpu_id)
            if cpu is None:
                raise DatabaseError(
                    f"{boards_file}: id '{board.id}': cpu_support references unknown cpu '{cpu_id}'"
                )
            if cpu.socket != board.socket:  # type: ignore[attr-defined]
                raise DatabaseError(
                    f"{boards_file}: id '{board.id}': cpu_support lists '{cpu_id}' "
                    f"from another socket"
                )
        # A curated list must be exhaustive: cpu_not_in_support_list is a blocker.
        for cpu in groups["cpu"].values():
            same_socket = cpu.socket == board.socket  # type: ignore[attr-defined]
            if same_socket and cpu.id not in support:
                raise DatabaseError(
                    f"{boards_file}: id '{board.id}': cpu_support must list every "
                    f"{board.socket} cpu in the database; missing '{cpu.id}'"  # type: ignore[attr-defined]
                )

    path_category = {"cpu": "cpu", "gpu": "gpu", "board": "motherboard"}
    for rule in rules:
        for pid in rule.suggest:
            if pid not in category_of:
                raise DatabaseError(
                    f"{RULES_FILE}: rule '{rule.id}': suggests unknown part '{pid}'"
                )
        for cond in [*rule.when, *rule.requires]:
            obj, field = split_path(cond.left)
            if field != "id" or "value" not in cond.model_fields_set:
                continue
            expected = rule.applies_to if obj == "candidate" else path_category[obj]
            values = cond.value if isinstance(cond.value, list) else [cond.value]
            for pid in values:
                if category_of.get(pid) != expected:  # type: ignore[arg-type]
                    raise DatabaseError(
                        f"{RULES_FILE}: rule '{rule.id}': condition references unknown "
                        f"{expected} '{pid}'"
                    )


def load_database(data_dir: Path) -> Database:
    """Load and validate every database file in ``data_dir``.

    Raises :class:`DatabaseError` naming the file (and part/rule id when known) on any missing
    file, invalid JSON, schema violation, duplicate id or dangling reference.
    """
    data_dir = Path(data_dir)
    groups: dict[str, dict[str, Part]] = {}
    seen: dict[str, str] = {}
    for category, name in PART_FILES.items():
        parts: dict[str, Part] = {}
        for part in _load_list(data_dir, name, PART_MODELS[category]):  # type: ignore[index]
            if part.id in seen:
                raise DatabaseError(
                    f"{name}: duplicate id '{part.id}' (already defined in {seen[part.id]})"
                )
            seen[part.id] = name
            parts[part.id] = part
        groups[category] = parts

    rules: list[Rule] = _load_list(data_dir, RULES_FILE, Rule)
    rule_ids: set[str] = set()
    for rule in rules:
        if rule.id in rule_ids:
            raise DatabaseError(f"{RULES_FILE}: duplicate rule id '{rule.id}'")
        rule_ids.add(rule.id)
    _check_refs(groups, rules)

    try:
        meta = Meta.model_validate(_read_json(data_dir, META_FILE))
    except ValidationError as exc:
        raise DatabaseError(f"{META_FILE}: {_describe(exc)}") from None

    return Database(
        cpus=groups["cpu"],
        gpus=groups["gpu"],
        ram=groups["ram"],
        storage=groups["storage"],
        motherboards=groups["motherboard"],
        psus=groups["psu"],
        rules=rules,
        updated=meta.updated,
        sources=meta.sources,
    )
