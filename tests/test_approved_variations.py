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
    "(11) DBLS RT HIDE", "(11) DBLS LT HUG", "(20) DBLS RT HUG",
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
def test_swaps_reuse_complete_base_positions(base, location, variation, other):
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
    assert b["H"] == a[other] and b[other] == a["H"]
    assert {k:v for k,v in a.items() if k not in {"H",other}} == {
        k:v for k,v in b.items() if k not in {"H",other}}
    assert sorted((x,y) for x,y,_ in a.values()) == sorted((x,y) for x,y,_ in b.values())


@pytest.mark.parametrize("modifier", ["ON", "HO", "DON"])
@pytest.mark.parametrize("variation,other", SWAPS.items())
def test_dbls_modifiers_apply_before_swap(modifier, variation, other):
    s = MarcusSystem(ROOT)
    r = s.parse(f"(11) DBLS RT {modifier} {variation}", card_type="FORMATION_CARD")
    assert r.renderable, r.blockers
    b = s.generate_coordinates(r.resolved_ids["formations"], modifier=modifier, drawing_id=r.drawing_id)
    a = s.generate_coordinates(r.resolved_ids["formations"], modifier=modifier, variation=variation, drawing_id=r.drawing_id)
    assert [(p.x,p.y,p.los_status) for p in a if p.player == "H"] == [
        (p.x,p.y,p.los_status) for p in b if p.player == other]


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
        labels = {e.get("data-player"):e for e in ET.parse(svg).getroot().iter()
                  if e.tag.endswith("}text") and e.get("data-player")}
        for player in scene["offensive_players"]:
            if player["player"] in ("H","X","Y","Z"):
                e = labels[player["player"]]
                assert float(e.get("x")) == pytest.approx(player["x"], abs=.001)
