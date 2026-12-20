import pytest

from pc_advisor.data.loader import DEFAULT_DATA_DIR, load_database
from pc_advisor.engine.matching import match_part, normalize_name


@pytest.fixture(scope="module")
def db():
    return load_database(DEFAULT_DATA_DIR)


@pytest.mark.parametrize(
    ("name", "group", "expected"),
    [
        ("AMD Ryzen 5 5500", "cpu", "ryzen_5_5500"),
        ("amd   ryzen 5  5500", "cpu", "ryzen_5_5500"),
        ("AMD Ryzen 5 5600X 6-Core Processor", "cpu", "ryzen_5_5600x"),
        ("AMD Ryzen 7 5700X3D 8-Core Processor", "cpu", "ryzen_7_5700x3d"),
        ("Radeon RX 6600", "gpu", "rx_6600"),
        ("AMD Radeon RX 6600", "gpu", "rx_6600"),
        ("NVIDIA GeForce RTX 4060", "gpu", "rtx_4060"),
        ("B450M-HDV R4.0", "motherboard", "asrock_b450m_hdv_r40"),
        ("ASRock B450M-HDV R4.0", "motherboard", "asrock_b450m_hdv_r40"),
        ("Lexar SSD NM620 1TB", "storage", "lexar_nm620_1tb"),
    ],
)
def test_match_known_parts(db, name, group, expected):
    part = match_part(name, db.group(group))
    assert part is not None
    assert part.id == expected


@pytest.mark.parametrize(
    ("name", "group"),
    [
        (None, "cpu"),
        ("", "cpu"),
        ("   ", "gpu"),
        ("Intel Core i5-12400", "cpu"),
        # Not in the DB: must never fall back to the plain RX 6600.
        ("Radeon RX 6600 XT", "gpu"),
        ("AMD Radeon RX 6600M", "gpu"),
        # Raw multi-model lspci listing is ambiguous.
        ("Radeon RX 6600/6600 XT/6600M", "gpu"),
        ("Navi 23 [Radeon RX 6600/6600 XT/6600M]", "gpu"),
        # Ryzen 5 5600 must not match a 5600X string and vice versa.
        ("AMD Ryzen 5 5600G", "cpu"),
        ("Unknown Board 9000", "motherboard"),
    ],
)
def test_match_unknown_or_ambiguous_returns_none(db, name, group):
    assert match_part(name, db.group(group)) is None


def test_match_ambiguous_between_two_parts_returns_none(db):
    a = db.cpus["ryzen_5_5600"]
    b = a.model_copy(update={"id": "dup_5600"})
    assert match_part("AMD Ryzen 5 5600", {a.id: a, b.id: b}) is None


def test_match_empty_mapping():
    assert match_part("AMD Ryzen 5 5500", {}) is None


def test_normalize_name():
    assert normalize_name("  AMD  Radeon RX 6600 ") == "rx 6600"
    assert normalize_name("NVIDIA GeForce RTX 4070") == "rtx 4070"
    assert normalize_name("AMD Ryzen 5 5600X 6-Core Processor") == "ryzen 5 5600x"


def test_bare_b450m_hdv_without_revision_is_not_matched(db):
    # Other revisions of the board have different BIOS/CPU support; never assume R4.0.
    assert match_part("B450M-HDV", db.motherboards) is None
