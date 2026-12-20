import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from pc_advisor.data.loader import (
    DEFAULT_DATA_DIR,
    Cpu,
    Database,
    DatabaseError,
    Motherboard,
    load_database,
)


@pytest.fixture
def data_copy(tmp_path: Path) -> Path:
    """A writable copy of the real database."""
    dst = tmp_path / "data"
    shutil.copytree(DEFAULT_DATA_DIR, dst)
    return dst


def _edit(data_dir: Path, name: str, fn) -> None:
    path = data_dir / name
    content = json.loads(path.read_text())
    fn(content)
    path.write_text(json.dumps(content))


# --- real database -------------------------------------------------------------------------


def test_real_database_loads():
    db = load_database(DEFAULT_DATA_DIR)
    assert isinstance(db, Database)
    assert db.updated == date(2026, 11, 20)
    assert db.sources
    for group in (db.cpus, db.gpus, db.ram, db.storage, db.motherboards, db.psus):
        assert group, "every part file must have entries"
    assert db.rules


def test_real_database_user_board_is_weak_vrm():
    db = load_database(DEFAULT_DATA_DIR)
    board = db.motherboards["asrock_b450m_hdv_r40"]
    assert isinstance(board, Motherboard)
    assert board.vrm == "weak"
    assert board.socket == "AM4"
    assert board.ram_type == "DDR4"
    assert board.ram_slots == 2
    # 5700X3D needs a newer BIOS than the 5000-series launch BIOS on this board
    assert board.cpu_support is not None
    assert board.cpu_support["ryzen_5_5500"] == "P4.90"
    assert board.cpu_support["ryzen_7_5700x3d"] == "P10.01"


def test_real_database_seed_parts_present():
    db = load_database(DEFAULT_DATA_DIR)
    for cpu in (
        "ryzen_5_5500",
        "ryzen_5_5600",
        "ryzen_5_5600x",
        "ryzen_7_5700x",
        "ryzen_7_5700x3d",
        "ryzen_7_5800x3d",
        "ryzen_5_7600",
        "ryzen_7_7800x3d",
    ):
        assert isinstance(db.cpus[cpu], Cpu)
    assert db.cpus["ryzen_5_7600"].socket == "AM5"
    for gpu in (
        "rx_6600",
        "rx_6700_xt",
        "rx_7600",
        "rx_7700_xt",
        "rx_7800_xt",
        "rtx_3060_12gb",
        "rtx_4060",
        "rtx_4070",
    ):
        assert gpu in db.gpus
    assert {r.id for r in db.rules} >= {
        "cpu_needs_bios",
        "cpu_vs_weak_vrm",
        "ram_type_matches_board",
        "gpu_psu_headroom",
    }


def test_get_finds_part_in_any_group():
    db = load_database(DEFAULT_DATA_DIR)
    assert db.get("rx_6600") is db.gpus["rx_6600"]
    assert db.get("nope") is None


# --- validation failures -------------------------------------------------------------------


def test_missing_field_names_file_and_id(data_copy):
    def drop_tdp(cpus):
        del cpus[0]["tdp_w"]

    _edit(data_copy, "cpus.json", drop_tdp)
    first_id = json.loads((data_copy / "cpus.json").read_text())[0]["id"]
    with pytest.raises(DatabaseError) as exc:
        load_database(data_copy)
    assert "cpus.json" in str(exc.value)
    assert first_id in str(exc.value)
    assert "tdp_w" in str(exc.value)


@pytest.mark.parametrize("score", [-1, 101])
def test_perf_score_out_of_range(data_copy, score):
    _edit(data_copy, "gpus.json", lambda g: g[0].update(perf_score=score))
    with pytest.raises(DatabaseError) as exc:
        load_database(data_copy)
    assert "gpus.json" in str(exc.value)
    assert "perf_score" in str(exc.value)


def test_duplicate_id_across_files(data_copy):
    _edit(data_copy, "psus.json", lambda p: p[0].update(id="rx_6600"))
    with pytest.raises(DatabaseError) as exc:
        load_database(data_copy)
    assert "rx_6600" in str(exc.value)
    assert "duplicate" in str(exc.value).lower()


def test_rule_suggesting_unknown_part(data_copy):
    def bad(rules):
        rules[0]["suggest"] = ["placa_que_nao_existe"]

    _edit(data_copy, "rules.json", bad)
    with pytest.raises(DatabaseError) as exc:
        load_database(data_copy)
    assert "rules.json" in str(exc.value)
    assert "placa_que_nao_existe" in str(exc.value)


def test_rule_condition_on_unknown_id_value(data_copy):
    def bad(rules):
        rules[0]["when"].append({"left": "board.id", "op": "eq", "value": "ghost_board"})

    _edit(data_copy, "rules.json", bad)
    with pytest.raises(DatabaseError, match="ghost_board"):
        load_database(data_copy)


def test_board_cpu_support_unknown_cpu(data_copy):
    def bad(boards):
        boards[0]["cpu_support"] = {"ryzen_9_ghost": "P1.00"}

    _edit(data_copy, "motherboards.json", bad)
    with pytest.raises(DatabaseError, match="ryzen_9_ghost"):
        load_database(data_copy)


@pytest.mark.parametrize(
    "condition",
    [
        {"left": "candidate.no_such_field", "op": "eq", "value": 1},
        {"left": "wallet.money", "op": "eq", "value": 1},
        {"left": "candidate.tdp_w", "op": "approx", "value": 1},
        {"left": "candidate.tdp_w", "op": "le"},
        {"left": "candidate.tdp_w", "op": "le", "value": 1, "right": "board.max_cpu_tdp_w"},
        {"left": "candidate.tdp_w", "op": "le", "value": "muito"},
        {"left": "board.vrm", "op": "eq", "value": "fraquinho"},
        {"left": "candidate.tdp_w", "op": "le", "value": 1, "code": "__import__('os')"},
    ],
)
def test_rule_condition_rejected(data_copy, condition):
    def bad(rules):
        rule = next(r for r in rules if r["applies_to"] == "cpu")
        rule["when"] = [condition]

    _edit(data_copy, "rules.json", bad)
    with pytest.raises(DatabaseError, match="rules.json"):
        load_database(data_copy)


def test_rule_message_unknown_placeholder(data_copy):
    _edit(data_copy, "rules.json", lambda r: r[0].update(message_pt="Oi {os.environ}"))
    with pytest.raises(DatabaseError, match="placeholder"):
        load_database(data_copy)


def test_unknown_extra_field_rejected(data_copy):
    _edit(data_copy, "storage.json", lambda s: s[0].update(price_brl=999))
    with pytest.raises(DatabaseError, match="storage.json"):
        load_database(data_copy)


def test_unknown_tag_rejected(data_copy):
    _edit(data_copy, "ram.json", lambda r: r[0].update(tags=["turbo"]))
    with pytest.raises(DatabaseError, match="turbo"):
        load_database(data_copy)


def test_invalid_json_and_missing_file(data_copy):
    (data_copy / "gpus.json").write_text("{not json")
    with pytest.raises(DatabaseError, match="gpus.json"):
        load_database(data_copy)
    (data_copy / "gpus.json").unlink()
    with pytest.raises(DatabaseError, match="gpus.json"):
        load_database(data_copy)


def test_meta_bad_date(data_copy):
    _edit(data_copy, "meta.json", lambda m: m.update(updated="ontem"))
    with pytest.raises(DatabaseError, match="meta.json"):
        load_database(data_copy)


# --- fix round 1: strict literals and types ------------------------------------------------


@pytest.mark.parametrize(
    "condition",
    [
        {"left": "candidate.tags", "op": "contains", "value": "gamng"},
        {"left": "board.vrm", "op": "in", "value": ["fraco"]},
        {"left": "board.vrm", "op": "eq", "right": "candidate.socket"},
        {"left": "board.ram_type", "op": "in", "right": "candidate.tags"},
        {"left": "candidate.tags", "op": "contains", "right": "board.vrm"},
        {"left": "candidate.socket", "op": "in", "value": []},
        {"left": "candidate.socket", "op": "in", "value": "AM4"},
    ],
)
def test_rule_literal_and_choice_mismatch_rejected(data_copy, condition):
    def bad(rules):
        rule = next(r for r in rules if r["applies_to"] == "cpu")
        rule["when"] = [condition]

    _edit(data_copy, "rules.json", bad)
    with pytest.raises(DatabaseError) as exc:
        load_database(data_copy)
    assert "rules.json" in str(exc.value)
    assert "cpu_am5_needs_new_board" in str(exc.value)


@pytest.mark.parametrize(
    ("name", "field", "value"),
    [
        ("cpus.json", "perf_score", "55"),
        ("cpus.json", "cooler_included", "yes"),
        ("cpus.json", "tdp_w", 65.0),
        ("cpus.json", "cores", True),
        ("gpus.json", "vram_gb", "8"),
    ],
)
def test_part_fields_are_not_coerced(data_copy, name, field, value):
    _edit(data_copy, name, lambda parts: parts[0].update({field: value}))
    first_id = json.loads((data_copy / name).read_text())[0]["id"]
    with pytest.raises(DatabaseError) as exc:
        load_database(data_copy)
    assert name in str(exc.value)
    assert first_id in str(exc.value)
    assert field in str(exc.value)


def test_meta_date_must_be_iso_string(data_copy):
    _edit(data_copy, "meta.json", lambda m: m.update(updated=20261120))
    with pytest.raises(DatabaseError, match="meta.json"):
        load_database(data_copy)


def test_cpu_support_must_be_exhaustive(data_copy):
    def drop(boards):
        hdv = next(b for b in boards if b["id"] == "asrock_b450m_hdv_r40")
        del hdv["cpu_support"]["ryzen_5_5600"]

    _edit(data_copy, "motherboards.json", drop)
    with pytest.raises(DatabaseError) as exc:
        load_database(data_copy)
    assert "asrock_b450m_hdv_r40" in str(exc.value)
    assert "ryzen_5_5600" in str(exc.value)


def test_cpu_support_rejects_other_socket(data_copy):
    def add(boards):
        hdv = next(b for b in boards if b["id"] == "asrock_b450m_hdv_r40")
        hdv["cpu_support"]["ryzen_5_7600"] = "P1.00"

    _edit(data_copy, "motherboards.json", add)
    with pytest.raises(DatabaseError, match="ryzen_5_7600"):
        load_database(data_copy)


def test_board_socket_vs_current_cpu_rules():
    db = load_database(DEFAULT_DATA_DIR)
    rules = {r.id: r for r in db.rules}
    for rid, socket in (
        ("board_socket_vs_current_cpu_am5", "AM5"),
        ("board_socket_vs_current_cpu_am4", "AM4"),
    ):
        rule = rules[rid]
        assert rule.applies_to == "motherboard"
        assert rule.severity == "blocker"
        assert [(c.left, c.op, c.right) for c in rule.requires] == [
            ("candidate.socket", "eq", "cpu.socket")
        ]
        assert rule.when[0].value == socket
        assert all(db.cpus[pid].socket == socket for pid in rule.suggest)
        assert rule.suggest


def test_min_bios_placeholder_allowed_in_motherboard_rules_only(data_copy):
    def bad(rules):
        rule = next(r for r in rules if r["applies_to"] == "ram")
        rule["message_pt"] = "BIOS {min_bios}"

    _edit(data_copy, "rules.json", bad)
    with pytest.raises(DatabaseError, match="min_bios"):
        load_database(data_copy)


def test_real_database_has_board_bios_rules():
    db = load_database(DEFAULT_DATA_DIR)
    ids = {r.id for r in db.rules}
    assert {"board_cpu_support_unverified", "board_needs_bios_for_current_cpu"} <= ids
