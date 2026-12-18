"""Coach-approved compatibility and position swaps; no invented landmarks."""
import io
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from marcus_cad.system import MarcusSystem

ROOT = Path(__file__).resolve().parents[1]
BASES = ["DBLS RT", "DBLS LT", "RT ON", "LT ON",
         "TRIPS RT", "TRIPS LT", "TREY RT ON", "TREY LT ON"]
SWAPS = {"HAY": "Y", "HAZE": "Z", "HOAX": "X"}


@pytest.mark.parametrize("call,reason", [
    ("(11) DBLS RT OPEN", "VARIATION_NOT_APPROVED_FOR_FORMATION"),
    ("(12) TREY LT OPEN", "VARIATION_NOT_APPROVED_FOR_FORMATION"),
    ("(12) RT OPEN", "VARIATION_FORMATION_PERSONNEL_APPROVAL_PENDING"),
    ("(21) LT OPEN", "VARIATION_FORMATION_PERSONNEL_APPROVAL_PENDING"),
    ("(22) RT OPEN", "VARIATION_FORMATION_PERSONNEL_APPROVAL_PENDING"),
    ("(11) DBLS RT WIDE", "VARIATION_NOT_APPROVED_FOR_PERSONNEL"),
    ("(12) DBLS LT HIDE", "VARIATION_NOT_APPROVED_FOR_PERSONNEL"),
    ("(12) DBLS RT HUG", "VARIATION_NOT_APPROVED_FOR_PERSONNEL"),
])
def test_invalid_scope_is_reported(call, reason):
    result = MarcusSystem(ROOT).parse(call, card_type="FORMATION_CARD")
    assert not result.renderable
    assert reason in {b["reason"] for b in result.blockers}


@pytest.mark.parametrize("call", [
    "(11) TWINS RT OPEN", "(11) TRIO LT OPEN", "(12) RT WIDE",
    "(11) DBLS LT HUG", "(20) DBLS RT HUG",
    "(11) DBLS RT SNUG", "(11) DBLS RT FLEX", "(11) DBLS RT SQUEEZE",
    "(11) DBLS RT STACK",
])
def test_allowed_scope_never_invents_geometry(call):
    result = MarcusSystem(ROOT).parse(call, card_type="FORMATION_CARD")
    assert not result.renderable and result.variation
    assert not result.unknown_offense_tokens
    reasons = {b["reason"] for b in result.blockers}
    assert "COACH_APPROVED_GEOMETRY_PENDING" in reasons
    assert not any(r.startswith("VARIATION_NOT_APPROVED") for r in reasons)


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("location", ["LH", "LM", "M", "RM", "RH"])
@pytest.mark.parametrize("variation,other", SWAPS.items())
def test_swaps_preserve_player_los_status_and_depth(base, location, variation, other):
    system = MarcusSystem(ROOT)
    call = f"{location} (11) {base}"
    original = system.parse(call, card_type="FORMATION_CARD")
    modified = system.parse(f"{call} {variation}", card_type="FORMATION_CARD")
    assert original.renderable and modified.renderable, modified.blockers
    assert modified.drawing_id == original.drawing_id
    def coordinates(r):
        return {p.player: (p.x, p.y, p.los_status) for p in system.generate_coordinates(
            r.resolved_ids["formations"], personnel=r.personnel, field_location=r.field_location,
            modifier=r.modifier, variation=r.variation, drawing_id=r.drawing_id)}
    a, b = coordinates(original), coordinates(modified)
    assert len(a) == len(b) == 11
    assert b["H"] == (a[other][0], *a["H"][1:])
    assert b[other] == (a["H"][0], *a[other][1:])
    assert all(b[name][1:] == a[name][1:] for name in a)
    assert {k:v for k,v in a.items() if k not in {"H",other}} == {
        k:v for k,v in b.items() if k not in {"H",other}}
    assert sorted(x for x,_,_ in a.values()) == sorted(x for x,_,_ in b.values())


@pytest.mark.parametrize("direction", ["RT", "LT"])
@pytest.mark.parametrize("location", ["LH", "LM", "M", "RM", "RH"])
@pytest.mark.parametrize("modifier", ["ON", "HO", "DON"])
@pytest.mark.parametrize("variation,other", SWAPS.items())
def test_dbls_modifiers_apply_before_swap(direction, location, modifier, variation, other):
    s = MarcusSystem(ROOT)
    r = s.parse(f"{location} (11) DBLS {direction} {modifier} {variation}", card_type="FORMATION_CARD")
    assert r.renderable, r.blockers
    args = dict(modifier=modifier, field_location=location, drawing_id=r.drawing_id)
    before = {p.player:p for p in s.generate_coordinates(r.resolved_ids["formations"], **args)}
    after = {p.player:p for p in s.generate_coordinates(r.resolved_ids["formations"], variation=variation, **args)}
    assert after["H"].x == before[other].x
    assert after[other].x == before["H"].x
    for name in before:
        assert (after[name].y, after[name].los_status) == (before[name].y, before[name].los_status)


def test_batch_pdf_exports_swaps_and_reports_blockers(monkeypatch, tmp_path):
    import marcus_cad.web as web
    monkeypatch.setattr(web, "WEB_OUTPUT_ROOT", tmp_path)
    calls = [f"{location} (11) DBLS {direction} {variant}"
             for location,direction in [("LH","RT"),("RH","LT"),("M","RT")]
             for variant in SWAPS]
    calls += ["(11) DBLS RT WIDE", "(11) DBLS RT STACK", "(11) TWINS RT OPEN"]
    client = TestClient(web.app)
    response = client.post("/api/pdf", json={"call":"\n".join(calls), "card_type":"FORMATION_CARD"})
    assert response.status_code == 200
    data = response.json()
    assert data["summary"] == {"total":12,"generated":9,"blocked":3}
    pdf = client.get(data["packet_pdf"])
    assert len(PdfReader(io.BytesIO(pdf.content)).pages) == 10
    assert "Blocked Calls Report" in PdfReader(io.BytesIO(pdf.content)).pages[-1].extract_text()
    # Verify every rendered SVG label's actual position against generated coordinates.
    svgs = list(tmp_path.rglob("card.svg"))
    assert len(svgs) == 9
    for svg in svgs:
        scene = json.loads((svg.parent / "drawing_scene.json").read_text())
        root = ET.parse(svg).getroot()
        labels = {e.get("data-player"):e for e in root.iter()
                  if e.tag.endswith("}text") and e.get("data-player")}
        circles = {e.get("data-player"):e for e in root.iter()
                   if e.tag.endswith("}circle") and e.get("data-player")}
        for player in scene["offensive_players"]:
            if player["player"] in ("H","X","Y","Z"):
                e = labels[player["player"]]
                assert float(e.get("x")) == pytest.approx(player["x"], abs=.001)
                assert float(circles[player["player"]].get("cx")) == pytest.approx(player["x"], abs=.001)
                assert float(circles[player["player"]].get("cy")) == pytest.approx(player["y"], abs=.001)
        # On unmodified DBLS, X/Z remain on and H/Y remain off in the actual SVG.
        assert float(circles["X"].get("cy")) == float(circles["Z"].get("cy"))
        assert float(circles["H"].get("cy")) == float(circles["Y"].get("cy"))
        assert float(circles["X"].get("cy")) < float(circles["H"].get("cy"))

@pytest.mark.parametrize("variation,other", SWAPS.items())
def test_standalone_variation_preserves_eligibility(variation, other):
    from marcus_cad.variations import apply_variation
    original = [
        {"label": "H", "svg_x": 100, "svg_y": 550, "los_status": "OFF"},
        {"label": other, "svg_x": 500, "svg_y": 500, "los_status": "ON"},
    ]
    changed = apply_variation(original, variation)
    assert changed == [
        {**original[0], "svg_x": 500},
        {**original[1], "svg_x": 100},
    ]
    assert original[0]["svg_x"] == 100

@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("location", ["LH", "LM", "M", "RM", "RH"])
def test_hide_is_one_by_one_on_existing_side(base, location):
    s = MarcusSystem(ROOT)
    original = s.parse(f"{location} (11) {base}", card_type="FORMATION_CARD")
    changed = s.parse(f"{location} (11) {base} HIDE", card_type="FORMATION_CARD")
    assert original.renderable and changed.renderable, changed.blockers
    def coords(r):
        return {p.player: p for p in s.generate_coordinates(
            r.resolved_ids["formations"], personnel=r.personnel,
            field_location=r.field_location, modifier=r.modifier,
            variation=r.variation, drawing_id=r.drawing_id)}
    a, b = coords(original), coords(changed)
    assert len(a) == len(b) == 11
    side = 1 if a["H"].x > a["C"].x else -1
    tackle, = [a[n] for n in ("LT","RT") if side * (a[n].x - a["C"].x) > 0]
    # Independent expected scales for the approved 1600x920 and 1700x950
    # field templates; not derived from the operation under test.
    sx, sy = (1490 / (160 / 3), 680 / 30) if "DBLS" in base else (1580 / (160 / 3), 24)
    assert b["H"].x == pytest.approx(tackle.x + side * sx, abs=.001)
    assert b["H"].y == pytest.approx(tackle.y + sy, abs=.001)
    assert b["H"].los_status == a["H"].los_status
    assert b["H"].y > tackle.y
    assert all(a[k] == b[k] for k in a if k != "H")


@pytest.mark.parametrize("direction", ["RT", "LT"])
@pytest.mark.parametrize("location", ["LH", "LM", "M", "RM", "RH"])
@pytest.mark.parametrize("modifier", ["HO", "DON"])
def test_hide_does_not_move_an_on_ball_h_off(direction, location, modifier):
    s = MarcusSystem(ROOT)
    r = s.parse(f"{location} (11) DBLS {direction} {modifier} HIDE", card_type="FORMATION_CARD")
    assert not r.renderable
    assert any("HIDE requires H off the LOS" in b["reason"] for b in r.blockers)


@pytest.mark.parametrize("direction", ["RT", "LT"])
def test_hide_preserves_on_modifier(direction):
    s = MarcusSystem(ROOT)
    r = s.parse(f"(11) DBLS {direction} ON HIDE", card_type="FORMATION_CARD")
    assert r.renderable, r.blockers
    args = dict(modifier=r.modifier, drawing_id=r.drawing_id)
    before = {p.player:p for p in s.generate_coordinates(r.resolved_ids["formations"], **args)}
    after = {p.player:p for p in s.generate_coordinates(r.resolved_ids["formations"], variation=r.variation, **args)}
    assert after["H"].los_status == "OFF"
    assert after["H"].y > before["H"].y
    assert all(before[k] == after[k] for k in before if k != "H")

@pytest.mark.parametrize("variation", ["HIDE", "HAY", "HAZE", "HOAX"])
def test_variation_title_includes_variation_without_explicit_location(variation, tmp_path):
    call = f"(11) DBLS RT {variation}"
    s = MarcusSystem(ROOT)
    manifest = s.draw(call, tmp_path, card_type="FORMATION_CARD")
    assert manifest["coordinate_validation"]["valid"]
    tree = ET.parse(tmp_path / "card.svg")
    heading, = [e for e in tree.getroot().iter()
                if e.tag.endswith("}text") and float(e.get("y", "999")) < 115]
    assert heading.text == call
