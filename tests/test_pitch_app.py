"""Tests de la presentación (`ui/pitch_app.py`): se recorre entera sin
errores, y el caso precalculado sigue siendo la decisión real registrada.
Sin red: no se pulsa la auditoría en directo."""

import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "ui" / "pitch_app.py")


def test_precomputed_case_matches_the_registered_decision():
    case = json.loads((ROOT / "pitch_demo" / "precomputed" / "case.json").read_text())
    log = json.loads((ROOT / "seed_pool" / "inference_log.json").read_text())
    entry = next(e for e in log if e["record"]["sequence"] == case["decision"]["sequence"])
    assert case["votes"] == entry["record"]["votes_per_label"]
    assert case["seed"]["id"] == entry["record"]["seed_id"]
    assert case["decision"]["record_sha256"] == entry["record_sha256"]
    for i in range(case["num_thumbs"]):
        assert (ROOT / "pitch_demo" / "precomputed" / f"noisy_{i:02d}.png").exists()


def test_every_slide_and_step_renders():
    at = AppTest.from_file(APP, default_timeout=60).run()
    seen = set()
    for _ in range(40):
        assert not at.exception, at.exception
        seen.add((at.session_state.slide, at.session_state.step))
        nxt = at.button(key="nav_next")
        if nxt.disabled:
            break
        nxt.click().run()
    assert at.session_state.slide == 14
    assert len(seen) == 20  # 15 diapositivas, 5 con revelación


def test_previous_goes_back_to_the_revealed_step():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.session_state.slide, at.session_state.step = 2, 0
    at.run()
    at.button(key="nav_prev").click().run()
    assert (at.session_state.slide, at.session_state.step) == (1, 1)
