from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_hyp_b_spec_is_design_only():
    spec = ROOT / "docs" / "research" / "HYP-B-001_SPEC.md"
    text = spec.read_text(encoding="utf-8")

    assert "HYP-B-001 — Breakout + Retest" in text
    assert "DESIGN ONLY — NOT YET IMPLEMENTED" in text
    assert "BREAKOUT → RETEST → CONFIRMATION" in text
    assert "OOS and HOLDOUT must not be loaded during design or implementation testing." in text


def test_hyp_b_spec_defines_required_event_structure():
    spec = ROOT / "docs" / "research" / "HYP-B-001_SPEC.md"
    text = spec.read_text(encoding="utf-8")

    required = [
        "Breakout Definition",
        "Retest Definition",
        "Entry Event",
        "Invalidation",
        "Horizons",
        "Baseline",
        "Parameter Freeze Requirement",
        "Required Implementation Checks",
        "Reproducibility",
        "Safety Boundary",
    ]

    for item in required:
        assert item in text


def test_hyp_b_entry_point_is_design_only():
    script = ROOT / "scripts" / "run_step_7_4.py"
    text = script.read_text(encoding="utf-8")

    assert "HYP-B" in text
    assert "No strategy parameters are silently selected here." in text
    assert "No OOS/HOLDOUT data is loaded here." in text
    assert "NEXT: define HYP-B event specification before implementation." in text
