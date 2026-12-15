"""Regression coverage for approved formation assets and the live PDF endpoint."""
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from marcus_cad.system import MarcusSystem
from marcus_cad.web import app

ROOT = Path(__file__).resolve().parents[1]

@pytest.mark.parametrize("bare,located", [
    ("(11) TRIPS RT", "LH (11) TRIPS RT"),
    ("(11) TRIPS LT", "RH (11) TRIPS LT"),
    ("(11) TREY LT ON", "LH (11) TREY LT ON"),
    ("(11) TREY RT ON", "RH (11) TREY RT ON"),
])
def test_omitted_location_reuses_unique_approved_native_asset(bare, located, tmp_path):
    system = MarcusSystem(ROOT)
    first = system.parse(bare, card_type="FORMATION_CARD")
    second = system.parse(located, card_type="FORMATION_CARD")
    assert first.renderable and second.renderable
    assert first.drawing_id == second.drawing_id
    for resolution in (first, second):
        manifest = system.draw(resolution.source_call, tmp_path / resolution.source_call,
                               card_type="FORMATION_CARD")
        assert manifest["coordinate_validation"]["valid"]
        assert manifest["coordinate_validation"]["player_count"] == 11
    def players(call):
        return json.loads((tmp_path / call / "drawing_scene.json").read_text())["offensive_players"]
    assert players(bare) == players(located)

@pytest.mark.parametrize("call", [
    "(11) RT", "(11) LT", "(11) TREY RT", "(11) DBLS LT ON HUG",
    "(11) DBLS RT HO HUG", "(11) RT H ORBIT", "RH (11) TRIPS RT HO",
    "LH (11) RT ON H ORBIT", "(21) RT", "M (12) LT",
])
def test_unstored_or_unapproved_geometry_cannot_fall_back(call):
    result = MarcusSystem(ROOT).parse(call, card_type="FORMATION_CARD")
    assert not result.renderable
    assert result.blockers

def test_twelve_call_pdf_packet_keeps_valid_cards_and_blockers(monkeypatch, tmp_path):
    import marcus_cad.web as web
    monkeypatch.setattr(web, "WEB_OUTPUT_ROOT", tmp_path)
    calls = [
        "(11) DBLS RT", "(11) DBLS LT", "(11) RT ON", "(11) LT ON",
        "(11) TRIPS RT", "(11) TRIPS LT", "(11) TREY LT ON", "(11) TREY RT ON",
        "LH (11) TRIPS RT", "RH (11) TRIPS LT", "(11) RT", "(11) DBLS RT HO HUG",
    ]
    client = TestClient(app)
    response = client.post("/api/pdf", json={"call": "\n".join(calls), "card_type": "FORMATION_CARD"})
    assert response.status_code == 200
    data = response.json()
    assert data["summary"] == {"total": 12, "generated": 10, "blocked": 2}
    assert [item["success"] for item in data["items"]] == [True] * 10 + [False] * 2
    pdf = client.get(data["packet_pdf"])
    assert pdf.status_code == 200
    pages = PdfReader(io.BytesIO(pdf.content)).pages
    assert len(pages) == 11
    assert "Blocked Calls Report" in pages[-1].extract_text()

# Only locations whose existing geometry can be safely reused may render.
LOCATION_MATRIX = {
    "DBLS RT": {"LH", "LM", "M", "RM", "RH"},
    "DBLS LT": {"LH", "LM", "M", "RM", "RH"},
    "RT ON": {"LH", "LM", "M", "RM", "RH"},
    "LT ON": {"LH", "LM", "M", "RM", "RH"},
    "TRIPS RT": {"LH", "LM", "M", "RM", "RH"},
    "TRIPS LT": {"LH", "LM", "M", "RM", "RH"},
    "TREY LT ON": {"LH", "LM", "M", "RM", "RH"},
    "TREY RT ON": {"LH", "LM", "M", "RM", "RH"},
}

@pytest.mark.parametrize("formation", LOCATION_MATRIX)
@pytest.mark.parametrize("location", ["LH", "LM", "M", "RM", "RH"])
def test_formation_location_matrix(formation, location, tmp_path):
    import xml.etree.ElementTree as ET

    system = MarcusSystem(ROOT)
    call = f"{location} (11) {formation}"
    result = system.parse(call, card_type="FORMATION_CARD")
    assert result.renderable == (location in LOCATION_MATRIX[formation])
    if not result.renderable:
        assert result.blockers
        return
    manifest = system.draw(call, tmp_path, card_type="FORMATION_CARD")
    assert manifest["coordinate_validation"]["valid"]
    assert manifest["coordinate_validation"]["player_count"] == 11
    root = ET.parse(tmp_path / "card.svg").getroot()
    title, = [x for x in root.iter() if x.tag.endswith("}text") and float(x.get("y", "999")) < 115]
    assert title.text == call
    coordinates = system.generate_coordinates(
        result.resolved_ids["formations"], personnel=result.personnel,
        field_location=location, modifier=result.modifier, variation=result.variation, drawing_id=result.drawing_id,
    )
    geometry = system._load_geometry_index()[result.drawing_id]
    source = json.loads((ROOT / geometry["file"]).read_text())
    anchors = system._field_location_anchors(ROOT / source["source_svg"])
    assert next(c.x for c in coordinates if c.player == "C") == pytest.approx(anchors[location], abs=0.001)
    assert call in PdfReader(tmp_path / "card.pdf").pages[0].extract_text()

    # Compare rendered receiver positions directly to the original SVG field
    # number landmarks. Do not compare the output to another translated value.
    svg = ET.parse(ROOT / source["source_svg"]).getroot()
    number_x = {float(e.get("x")) for e in svg.iter()
                if e.tag.endswith("}text") and (e.text or "").strip().isdigit()
                and e.get("transform", "").startswith("rotate(")}
    left, right = min(number_x), max(number_x)
    by_player = {c.player: c for c in coordinates}
    assert sorted([by_player["X"].x, by_player["Z"].x]) == pytest.approx([left, right], abs=0.001)
    for receiver in ("X", "Z"):
        native = next(p for p in source["players"] if p["label"] == receiver)
        assert by_player[receiver].y == native["svg_y"]
        rendered, = [x for x in root.iter() if x.tag.endswith("}text")
                     and x.get("data-player") == receiver]
        assert float(rendered.get("x")) == pytest.approx(native["svg_x"], abs=0.001)
    if formation.startswith("DBLS"):
        for slot, a, b in (("H", "X", "LT"), ("Y", "RT", "Z")):
            assert by_player[slot].x == pytest.approx(
                (by_player[a].x + by_player[b].x) / 2, abs=0.001)

    # Independently check H's actual rendered position against the physical
    # same-side receiver and inside landmark, not the engine rule object.
    h, c = by_player["H"], by_player["C"]
    sign = 1 if h.x > c.x else -1
    outside, = [by_player[n] for n in ("X", "Z") if sign*(by_player[n].x-c.x)>0]
    tackle, = [by_player[n] for n in ("LT", "RT") if sign*(by_player[n].x-c.x)>0]
    inside = by_player["Y"] if formation.startswith("TREY") else tackle
    assert h.x == pytest.approx((outside.x + inside.x)/2, abs=0.001)
    assert h.y > c.y
    assert h.y == next(p["svg_y"] for p in source["players"] if p["label"] == "H")
    rendered_h, = [x for x in root.iter() if x.tag.endswith("}text") and x.get("data-player") == "H"]
    assert float(rendered_h.get("x")) == pytest.approx(h.x, abs=0.001)


    # Detached Y shares the base H midpoint rule in DBLS; in TRIPS,
    # its outside reference is the newly aligned H, not the wideout.
    if formation.startswith(("DBLS", "TRIPS")):
        y = by_player["Y"]
        sign = 1 if y.x > c.x else -1
        tackle, = [by_player[n] for n in ("LT", "RT") if sign*(by_player[n].x-c.x)>0]
        outside = h if formation.startswith("TRIPS") else next(
            by_player[n] for n in ("X", "Z") if sign*(by_player[n].x-c.x)>0)
        assert y.x == pytest.approx((tackle.x + outside.x)/2, abs=0.001)
        assert y.y > c.y
        assert y.y == next(p["svg_y"] for p in source["players"] if p["label"] == "Y")
        rendered_y, = [x for x in root.iter() if x.tag.endswith("}text")
                       and x.get("data-player") == "Y"]
        assert float(rendered_y.get("x")) == pytest.approx(y.x, abs=0.001)

@pytest.mark.parametrize("direction", ["RT", "LT"])
@pytest.mark.parametrize("location", ["LH", "LM", "M", "RM", "RH", None])
@pytest.mark.parametrize("modifier,on", [("ON", {"X","Y"}), ("HO", {"H","Z"}), ("DON", {"H","Y"})])
def test_dbls_modifier_preserves_horizontal_positions(direction, location, modifier, on, tmp_path):
    import xml.etree.ElementTree as ET
    system = MarcusSystem(ROOT)
    call = " ".join(x for x in (location, "(11)", "DBLS", direction) if x)
    base = system.parse(call, card_type="FORMATION_CARD")
    modified = system.parse(f"{call} {modifier}", card_type="FORMATION_CARD")
    assert modified.renderable, modified.blockers
    assert modified.drawing_id == base.drawing_id
    kwargs = dict(personnel="11", field_location=location, drawing_id=base.drawing_id)
    original = {p.player:p for p in system.generate_coordinates(base.resolved_ids["formations"], **kwargs)}
    updated = {p.player:p for p in system.generate_coordinates(base.resolved_ids["formations"], modifier=modifier, **kwargs)}
    assert all(original[n].x == p.x for n,p in updated.items())
    assert {n for n in ("X","H","Y","Z") if updated[n].los_status=="ON"} == on
    assert all(updated[n].y == original["X" if n in on else "H"].y for n in ("X","H","Y","Z"))
    assert all(updated[n] == original[n] for n in set(original)-{"X","H","Y","Z"})
    manifest = system.draw(f"{call} {modifier}", tmp_path, card_type="FORMATION_CARD")
    assert manifest["coordinate_validation"]["valid"]
    assert f"{call} {modifier}" in PdfReader(tmp_path/"card.pdf").pages[0].extract_text()
    root = ET.parse(tmp_path/"card.svg").getroot()
    for n in ("X","H","Y","Z"):
        label, = [e for e in root.iter() if e.tag.endswith("}text") and e.get("data-player")==n]
        assert float(label.get("x")) == pytest.approx(updated[n].x, abs=0.001)
        symbol, = [e for e in root.iter() if e.tag.endswith("}circle") and e.get("data-player")==n]
        assert float(symbol.get("cy")) == pytest.approx(updated[n].y, abs=0.001)
