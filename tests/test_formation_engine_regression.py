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
    "(11) RT", "(11) LT", "(11) TREY RT", "(11) DBLS LT ON",
    "(11) DBLS RT HO", "(11) RT H ORBIT", "RH (11) TRIPS RT",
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
        "LH (11) TRIPS RT", "RH (11) TRIPS LT", "(11) RT", "(11) DBLS RT HO",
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
    "DBLS RT": {"LM", "M", "RM"},
    "DBLS LT": {"LM", "M", "RM"},
    "RT ON": {"LM", "M", "RM"},
    "LT ON": {"LM", "M", "RM"},
    "TRIPS RT": {"LH"},
    "TRIPS LT": {"RH"},
    "TREY LT ON": {"LH"},
    "TREY RT ON": {"RH"},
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
        if formation in {"DBLS RT", "DBLS LT", "RT ON", "LT ON"}:
            assert any("exact hash geometry required" in b["reason"] for b in result.blockers)
        return
    manifest = system.draw(call, tmp_path, card_type="FORMATION_CARD")
    assert manifest["coordinate_validation"]["valid"]
    assert manifest["coordinate_validation"]["player_count"] == 11
    root = ET.parse(tmp_path / "card.svg").getroot()
    title, = [x for x in root.iter() if x.tag.endswith("}text") and float(x.get("y", "999")) < 115]
    assert title.text == call
    coordinates = system.generate_coordinates(
        result.resolved_ids["formations"], personnel=result.personnel,
        field_location=location, variation=result.variation, drawing_id=result.drawing_id,
    )
    geometry = system._load_geometry_index()[result.drawing_id]
    source = json.loads((ROOT / geometry["file"]).read_text())
    anchors = system._field_location_anchors(ROOT / source["source_svg"])
    assert next(c.x for c in coordinates if c.player == "C") == pytest.approx(anchors[location], abs=0.001)
    assert call in PdfReader(tmp_path / "card.pdf").pages[0].extract_text()
