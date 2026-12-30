"""Tarayıcıda üretilen ses için ses birimi adımı."""
import pytest
from fastapi.testclient import TestClient

from app import fonem
from app.main import app

pytestmark = pytest.mark.skipif(not fonem.var_mi(), reason="piper-tts kurulu değil")


def test_her_cumle_ayri_cevrilir():
    cumleler = fonem.cevir("Ankara başkenttir. Nüfusu 5 milyondur.")
    assert len(cumleler) == 2
    assert all(c[0] == 1 and c[-1] == 2 for c in cumleler)  # başlangıç ve bitiş işaretleri


def test_uc_nokta_ve_bos_metin():
    istemci = TestClient(app)
    yanit = istemci.post("/api/fonem", json={"text": "Merhaba."})
    assert yanit.status_code == 200 and len(yanit.json()["sentences"]) == 1
    assert istemci.post("/api/fonem", json={"text": ""}).status_code == 422
    assert istemci.post("/api/fonem", json={"text": "🙂"}).status_code == 200


def test_cok_cekirdek_basliklari():
    yanit = TestClient(app).get("/")
    assert yanit.headers["cross-origin-opener-policy"] == "same-origin"
    assert yanit.headers["cross-origin-embedder-policy"] == "credentialless"
