"""Catch API and schema-generator changes without a running server."""
import json

from app.core.config import PROJECT_ROOT
from app.main import app


def test_openapi_matches_documented_contract():
    snapshot = PROJECT_ROOT / "docs" / "openapi.json"
    assert app.openapi() == json.loads(snapshot.read_text(encoding="utf-8"))
