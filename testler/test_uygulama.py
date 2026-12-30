"""Hızlı testler. Yapay zekâ çağrılmaz, internet gerekmez: python -m pytest testler"""
import io
import os
import socket
import sys
import time
from pathlib import Path

os.environ.update(ORNEK_HAZIRLA="0", SES="tarayici", REDIS_URL="redis://127.0.0.1:1/0")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
import requests
from fastapi.testclient import TestClient

from app import ai, main, rag, scraper, search, tarayici
from app.cache import Cache, cache
from app.pdf import _duzenle, pdf_oku
from app.sinir import Sinir, sinir

MAKALE = "<html><head><title>Deneme</title></head><body><nav><p>Menü</p></nav><article>" + "".join(
    f"<h2>Bölüm {i}</h2><p>Bu {i}. bölümün uzunca bir paragrafıdır ve okunabilir metin içerir.</p>" for i in range(8)
) + "</article></body></html>"


class SahteYanit:
    """requests'in gerçek Response nesnesini ağ olmadan üretir."""

    def __new__(cls, url, kod=200, govde=b"", **basliklar):
        r = requests.Response()
        r.status_code, r.url = kod, url
        r.headers.update({k.replace("_", "-"): v for k, v in basliklar.items()})
        r.raw = io.BytesIO(govde)
        return r


@pytest.fixture(autouse=True)
def temiz(monkeypatch):
    cache._memory.clear()
    sinir._kayit.clear()
    ozet = lambda t, m: ("Kısa özet.", True)
    monkeypatch.setattr(ai, "summarize", ozet)
    monkeypatch.setattr(ai, "describe_images_direct", lambda g, b: ["Bir görsel."] * len(g))
    monkeypatch.setattr(main.ai, "enabled", lambda: True)
    monkeypatch.setattr(tarayici, "html_al", lambda *a: None)


@pytest.fixture
def ag(monkeypatch):
    """Adres -> yanıt sözlüğü; DNS ve HTTP istekleri buradan karşılanır."""
    yanitlar, istekler = {}, []

    def dns(ad, *a, **k):
        ip = {"ic.ornek.com": "10.0.0.5", "localhost": "127.0.0.1"}.get(ad, ad if ad[0].isdigit() else "93.184.216.34")
        return [(socket.AF_INET, 1, 6, "", (ip, 0))]

    def get(self, url, **k):
        istekler.append(url)
        return yanitlar[url]

    monkeypatch.setattr(socket, "getaddrinfo", dns)
    monkeypatch.setattr(requests.Session, "get", get)
    yanitlar["istekler"] = istekler
    return yanitlar


# --- güvenlik
@pytest.mark.parametrize("adres", ["http://127.0.0.1", "http://localhost:8000", "http://10.1.2.3", "http://192.168.1.1",
                                   "http://169.254.169.254/latest", "http://100.64.0.1", "http://0.0.0.0", "ftp://a.com"])
def test_yerel_adres_engellenir(ag, adres):
    with pytest.raises(scraper.ScrapeError):
        scraper.fetch(adres)
    assert ag["istekler"] == []


def test_yerel_adrese_yonlendirme_engellenir(ag):
    ag["https://kotu.com/"] = SahteYanit("https://kotu.com/", 302, Location="http://ic.ornek.com/gizli")
    with pytest.raises(scraper.ScrapeError, match="Yerel"):
        scraper.fetch("https://kotu.com/")
    assert ag["istekler"] == ["https://kotu.com/"]  # iç adrese hiç istek gitmedi


def test_normal_yonlendirme_calisir(ag):
    ag["https://a.com/"] = SahteYanit("https://a.com/", 301, Location="/yeni")
    ag["https://a.com/yeni"] = SahteYanit("https://a.com/yeni", 200, MAKALE.encode(), Content_Type="text/html; charset=utf-8")
    sayfa = scraper.scrape("https://a.com/")
    assert sayfa["url"] == "https://a.com/yeni" and "Bölüm 3" in sayfa["text"] and "Menü" not in sayfa["text"]


def test_sonsuz_yonlendirme_ve_buyuk_dosya(ag):
    ag["https://d.com/"] = SahteYanit("https://d.com/", 302, Location="https://d.com/")
    with pytest.raises(scraper.ScrapeError, match="yönlendirme"):
        scraper.fetch("https://d.com/")
    ag["https://b.com/"] = SahteYanit("https://b.com/", 200, b"x" * 5000)
    with pytest.raises(scraper.ScrapeError, match="büyük"):
        scraper.fetch("https://b.com/", max_bytes=1000)


def test_ipv6_icine_gizlenmis_yerel_adres():
    assert not scraper._genel_ip("::ffff:127.0.0.1") and not scraper._genel_ip("::1") and scraper._genel_ip("8.8.8.8")


# --- sınır
def test_kullanim_siniri():
    s = Sinir()
    assert [s.izin("a", 2, 0), s.izin("a", 2, 1), s.izin("b", 2, 1)] == [0, 0, 0]
    assert s.izin("a", 2, 2) == 59
    assert s.izin("a", 2, 61) == 0


def test_api_sinir_asilinca_429():
    istemci = TestClient(main.app)
    kodlar = [istemci.post("/api/analiz", json={"url": "http://127.0.0.1"}).status_code for _ in range(13)]
    assert kodlar == [422] * 12 + [429]


def test_render_ziyaretcileri_ayirir(monkeypatch):
    monkeypatch.setattr(main.config, "ON_RENDER", True)
    istemci = TestClient(main.app)
    def iste(ip):
        return istemci.post("/api/analiz", json={"url": "http://127.0.0.1"}, headers={"X-Forwarded-For": ip}).status_code
    assert [iste("1.1.1.1") for _ in range(13)][-1] == 429 and iste("2.2.2.2") == 422


# --- önbellek
def test_onbellek_suresi_ve_boyutu(monkeypatch):
    monkeypatch.setattr("app.cache.MAX_MEMORY_ITEMS", 3)
    c = Cache()
    c.set("a", {"x": 1}, ttl=-1)
    assert c.get("a") is None
    for i in range(5):
        c.set(str(i), {"i": i})
    assert c.get("0") is None and c.get("4") == {"i": 4} and len(c._memory) == 3


def test_ayni_konu_ikinci_kez_aranmaz(monkeypatch):
    sayac = []

    class Y:
        ok, status_code = True, 200
        json = staticmethod(lambda: {"query": {"search": [{"title": "Türk Kahvesi"}, {"title": "İstanbul"}]}})

    monkeypatch.setattr(search.requests, "get", lambda *a, **k: sayac.append(1) or Y)
    assert search.wikipedia_search("istanbul")[0] == "İstanbul"
    assert search.wikipedia_search("  İstanbul ")[0] == "İstanbul"
    assert len(sayac) == 1


def test_modelsiz_ozet_kisa_sure_saklanir(monkeypatch):
    monkeypatch.setattr(ai, "summarize", lambda t, m: ("yedek", False))
    main.process_page({"url": "u", "title": "t", "text": "m", "images": []}, "u")
    assert cache._memory[cache.key_for("u")][0] - time.time() < 121


# --- RAG
def uzun_metin():
    dolgu = "\n".join(f"Bölüm {i}\nBu paragrafta {i} numaralı sıradan konu genel hatlarıyla uzun uzun anlatılmaktadır." * 1 for i in range(400))
    return dolgu + "\nDepremler\nKentte 1938 yılında büyük bir deprem yaşanmış ve köprüler yıkılmıştır.\n" + dolgu


def test_rag_uzaktaki_bilgiyi_getirir():
    metin = uzun_metin()
    assert metin.index("1938") > 15000
    secilen = rag.ilgili_metin("Depremde ne zaman yıkım oldu?", metin)
    assert "1938" in secilen and len(secilen) < 15000 and secilen.startswith(metin[:1000])


def test_rag_kisa_sayfa_ve_genel_soru():
    assert rag.ilgili_metin("deprem", "kısa metin") == "kısa metin"
    metin = uzun_metin()
    assert rag.ilgili_metin("Bu ne?", metin) == metin[:15000]


def test_rag_onceki_soruyu_kullanir():
    assert "1938" in rag.ilgili_metin("Peki ne zaman?", uzun_metin(), "Köprüler nasıl yıkıldı?")


def test_turkce_kokler():
    assert rag.kokler("DEPREMLERİN İLK IŞIK") == ["depre", "ilk", "ışık"]


def test_dil_tanima():
    assert rag.turkce_mi("Bu şehir ve çevresi için bir plan") and not rag.turkce_mi("The history of the coffee and tea")


# --- PDF
def pdf_uret(metin: str) -> bytes:
    icerik = f"BT /F1 12 Tf 50 700 Td ({metin}) Tj ET".encode("latin-1")
    nesneler = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
                b"<</Length %d>>stream\n%s\nendstream" % (len(icerik), icerik),
                b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    cikti, yerler = b"%PDF-1.4\n", []
    for i, n in enumerate(nesneler, 1):
        yerler.append(len(cikti))
        cikti += b"%d 0 obj%s endobj\n" % (i, n)
    tablo = len(cikti)
    cikti += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % y for y in yerler)
    return cikti + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % tablo


def test_pdf_okuma_ve_hatalar():
    cumle = "Bu belge deneme icin yazilmis uzunca bir cumleden olusmaktadir ve okunabilir."
    sonuc = pdf_oku(pdf_uret(cumle), "ders notu.pdf")
    assert sonuc["title"] == "ders notu" and cumle in sonuc["text"]
    for veri, hata in ((b"merhaba", "PDF değil"), (b"%PDF-1.4 bozuk", "açılamadı"), (pdf_uret("kisa"), "taranmış")):
        with pytest.raises(scraper.ScrapeError, match=hata):
            pdf_oku(veri)
    assert _duzenle("yapay ze-\nkâ konusu\nburada biter.\n12\nYeni") == "yapay zekâ konusu burada biter.\nYeni"


def test_pdf_yukle_ve_soru_sor(monkeypatch):
    istemci = TestClient(main.app)
    veri = pdf_uret("Bu belge deneme icin yazilmis uzunca bir cumleden olusmaktadir ve okunabilir.")
    yanit = istemci.post("/api/pdf", content=veri, headers={"X-Dosya-Adi": "%C3%B6dev.pdf"}).json()
    assert yanit["title"] == "ödev" and yanit["kind"] == "pdf" and not yanit["cached"]
    assert istemci.post("/api/pdf", content=veri).json()["cached"]
    monkeypatch.setattr(ai, "answer", lambda s, sayfa, g: sayfa["title"])
    assert istemci.post("/api/sor", json={"url": yanit["url"], "question": "Adı ne?"}).json()["answer"] == "ödev"
    yok = istemci.post("/api/sor", json={"url": "belge:yok", "question": "?"})
    assert yok.status_code == 422 and "yeniden yükleyin" in yok.json()["detail"]
    assert istemci.post("/api/pdf", content=b"%PDF" + b"0" * (10 * 1024 * 1024)).status_code == 413


# --- JavaScript siteleri
def test_bos_sayfa_tarayiciyla_denenir(ag, monkeypatch):
    ag["https://js.com/"] = SahteYanit("https://js.com/", 200, b"<title>x</title><div id=app></div>", Content_Type="text/html")
    monkeypatch.setattr(tarayici, "html_al", lambda url, denetle: (MAKALE, url))
    assert "Bölüm 5" in scraper.scrape("https://js.com/")["text"]


def test_paragrafsiz_site_okunur():
    html = "<body><div class='menu'><a>Menüde duran uzunca bir bağlantı yazısı</a></div>" + "".join(
        f"<div><a href=#>Üniversitemizde {i}. bilim şenliği büyük ilgiyle başladı</a></div>" for i in range(6)) + "</body>"
    metin = scraper._parse(html, "https://a.com")["text"]
    assert "4. bilim şenliği" in metin and "Menüde" not in metin


def test_tarayici_yoksa_aciklama_verilir(ag):
    ag["https://js.com/"] = SahteYanit("https://js.com/", 200, b"<title></title>", Content_Type="text/html")
    with pytest.raises(scraper.ScrapeError, match="okunabilir metin"):
        scraper.scrape("https://js.com/")
