"""Kullanım rehberi: her cümlenin ses kaydı olmalı ve anlatılan tuşlar gerçekten çalışmalı."""
import re

from app.rehber_sesi import STATIC, cumleler


def test_her_cumlenin_kaydi_var():
    kayitlar = {p.stem for p in (STATIC / "rehber").glob("*.mp3") if p.stat().st_size > 2000}
    assert set(cumleler()) == kayitlar


def test_anlatilan_tuslar_tanimli():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    kod = "".join((STATIC / ad).read_text(encoding="utf-8") for ad in ("app.js", "dinleme.js"))
    tuslar = {t for grup in re.findall(r'data-tus="([^"]+)"', html) for t in grup.split()}
    for tus in tuslar - {"space", "escape"}:
        assert re.search(rf'(^|[\s.{{,"\[]){re.escape(tus)}"?\]?\s*[:=]', kod, re.M), tus
