from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_hyp_a_001_is_not_advanced_to_oos():
    decision = (
        ROOT
        / "docs"
        / "research"
        / "HYP-A-001_DECISION.md"
    )

    text = decision.read_text(encoding="utf-8")

    assert "WEAK — DO NOT ADVANCE TO OOS" in text
    assert "HOLDOUT remains untouched." in text
    assert "OOS/HOLDOUT must not be used to rescue or tune a weak TRAIN result." in text


def test_step_7_4_does_not_reference_holdout_execution():
    script = ROOT / "scripts" / "run_step_7_4.py"

    text = script.read_text(encoding="utf-8")

    assert "HYP-B" in text
    assert "OOS      = NOT TOUCHED" in text
    assert "HOLDOUT  = NOT TOUCHED" in text
    assert "No OOS/HOLDOUT data is loaded here." in text
