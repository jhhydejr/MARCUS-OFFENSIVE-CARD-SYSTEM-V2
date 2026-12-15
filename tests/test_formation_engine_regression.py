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
