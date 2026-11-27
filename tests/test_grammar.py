import pytest

from lpr import grammar as g


@pytest.fixture(autouse=True)
def strict():
    g.set_strict(True)
    yield
    g.set_strict(True)


@pytest.mark.parametrize("raw,display,fmt", [
    ("KL07AB1234", "KL 07 AB 1234", "standard"),
    ("kl-07 ab 1234", "KL 07 AB 1234", "standard"),
    ("IND KL 07 AB 1234", "KL 07 AB 1234", "standard"),   # HSRP hologram text stripped
    ("TN10CD4567", "TN 10 CD 4567", "standard"),
    ("MH12A1234", "MH 12 A 1234", "standard"),
    ("UP16ABC1234", "UP 16 ABC 1234", "standard"),
    ("DL3CAB1234", "DL 3C AB 1234", "delhi"),
    ("DL10SA0001", "DL 10S A 0001", "delhi"),
    ("22BH1234AA", "22 BH 1234 AA", "bh"),
    ("23BH0007C", "23 BH 0007 C", "bh"),
])
def test_valid_marks(raw, display, fmt):
    p = g.correct(raw)
    assert p.valid and p.display == display and p.fmt == fmt and p.fixes == []


@pytest.mark.parametrize("raw", ["XX07AB1234", "GJ80", "1234", "", "KL07AB", "KLO7", "ABCDEFGHIJKLMNOP"])
def test_invalid_marks_are_not_invented(raw):
    p = g.correct(raw)
    assert not p.valid


def test_patent_example_3_format_violation_is_corrected():
    # 'S' in a digit position -> '5' (position-aware)
    p = g.correct("TN10CD4S67")
    assert p.valid and p.text == "TN10CD4567"
    assert [(f.pos, f.old, f.new) for f in p.fixes] == [(7, "S", "5")]


def test_patent_example_2_letter_digit_confusion():
    p = g.correct("KL07A81234")
    assert p.text == "KL07AB1234" and len(p.fixes) == 1


def test_state_code_must_exist():
    # 'K1' could become 'KI' but KI is not a state -> no correction
    assert not g.correct("K107AB1234").valid


def test_bh_series_correction():
    p = g.correct("2Z8H1234AA")
    assert p.valid and p.text == "22BH1234AA"


def test_minimum_substitutions_preferred():
    p = g.correct("MH12DE1433")
    assert p.valid and p.fixes == []


def test_strict_mode_toggle():
    assert not g.parse("MH12A9").valid
    g.set_strict(False)
    assert g.parse("MH12A9").valid
