from lpr.config import Settings
from lpr.fusion import FusionInput, fuse
from lpr.router import route


def r(valid=True, conf=0.95, text="KL07AB1234", consensus=None, n=0, fixes=0, s=None):
    return route(valid, conf, text, consensus, n, s or Settings(), fixes)


def test_accept_fast_path():
    assert r().reason == "accept" and not r().fallback


def test_grammar_violation_escalates_even_when_confident():
    assert r(valid=False, conf=0.99).reason == "grammar"


def test_low_confidence_escalates():
    assert r(conf=0.61).reason == "low_conf"


def test_disagreement_with_track_consensus():
    assert r(consensus="KL07AB1236", n=3).reason == "disagree"
    assert r(consensus="KL07AB1236", n=1).reason == "accept"   # need >= 2 prior readings


def test_heavy_correction_escalates():
    assert r(fixes=2).reason == "corrected"


def test_tau_is_configurable():
    s = Settings()
    s.thresholds.tau = 0.6
    assert r(conf=0.61, s=s).reason == "accept"


def test_patent_example_4_majority_fusion():
    reads = [FusionInput("KL07AB1234", 0.9)] * 5 + [FusionInput("KL07AB1236", 0.8)]
    f = fuse(reads)
    assert f.text == "KL07AB1234"
    assert f.conf > 0.95 and f.n_used == 6


def test_fusion_recovers_plate_no_single_frame_read():
    reads = [FusionInput("KL07AB1239", 0.9), FusionInput("KL07AB1234", 0.85), FusionInput("KL07A81234", 0.6, valid=False),
             FusionInput("KL07AB1234", 0.7)]
    assert fuse(reads).text == "KL07AB1234"


def test_fusion_uses_modal_length_only():
    reads = [FusionInput("KL07AB1234", 0.9), FusionInput("KL07AB1234", 0.8), FusionInput("KL07B1234", 0.99)]
    f = fuse(reads)
    assert f.text == "KL07AB1234" and f.n_used == 2


def test_fusion_empty():
    assert fuse([]) is None
