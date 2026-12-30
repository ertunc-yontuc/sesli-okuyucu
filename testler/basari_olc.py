"""Soru-cevap başarısını ölçer: eski yöntem (ilk 15.000 karakter) ile yeni yöntem (RAG) karşılaştırılır.

    python testler/basari_olc.py getirme   -> yalnızca doğru bölüm bulunuyor mu (modele istek gitmez)
    python testler/basari_olc.py           -> 60 soru modele sorulur (ücretsiz kota için yavaş gider)
Sayfa metinleri ve sonuçlar testler/sonuc klasörüne yazılır.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
KLASOR = Path(__file__).resolve().parent
sys.path.insert(0, str(KLASOR.parent))
from app import ai, config, rag, scraper  # noqa: E402

SONUC = KLASOR / "sonuc"
SORULAR = json.loads((KLASOR / "sorular.json").read_text(encoding="utf-8"))
YOK = r"yer alm[ıa]|bulunm[ua]|bilgi yok|belirtilme|içermiyor|içermemekte|yer verilme|mevcut değil"


def sayfa(ad: str) -> dict:
    dil, _, madde = ad.rpartition(":")
    dosya = SONUC / (re.sub(r"\W", "_", ad) + ".json")
    if not dosya.exists():
        SONUC.mkdir(exist_ok=True)
        s = scraper.scrape(f"https://{dil or 'tr'}.wikipedia.org/wiki/{madde}")
        dosya.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    return {**json.loads(dosya.read_text(encoding="utf-8")), "summary": "", "images": []}


def dogru_mu(soru: dict, metin: str) -> bool:
    return bool(re.search(soru["dogru"] or YOK, metin, re.I))


def getirme() -> None:
    for tur in ("bas", "derin", "ingilizce"):
        grup = [q for q in SORULAR if q["tur"] == tur]
        eski = [dogru_mu(q, sayfa(q["s"])["text"][:15000]) for q in grup]
        yeni = [dogru_mu(q, rag.ilgili_metin(q["soru"], sayfa(q["s"])["text"])) for q in grup]
        print(f"{tur:<10} {len(grup):>2} soru | ilk 15.000: {sum(eski):>2} | RAG: {sum(yeni):>2}")
        print("".join(f"   bulunamadı: {q['soru']}\n" for q, y in zip(grup, yeni) if not y), end="")


def modelle() -> None:
    kayit = []
    for i, q in enumerate(SORULAR, 1):
        s = sayfa(q["s"])
        satir = {"no": i, "tur": q["tur"], "soru": q["soru"]}
        for ad, p in (("eski", {**s, "text": s["text"][: config.MAX_TEXT_CHARS]}), ("yeni", s)):
            t = time.time()
            for _ in range(3):
                satir[ad] = ai.answer(q["soru"], p, [])
                if "kullanım sınırı" not in satir[ad]:
                    break
                time.sleep(20)
            satir[ad + "_sn"] = round(time.time() - t, 1)
            satir[ad + "_dogru"] = dogru_mu(q, satir[ad])
            time.sleep(3.5)
        kayit.append(satir)
        (SONUC / "cevaplar.json").write_text(json.dumps(kayit, ensure_ascii=False, indent=1), encoding="utf-8")
    for tur in ("bas", "derin", "ingilizce", "yok"):
        g = [k for k in kayit if k["tur"] == tur]
        print(f"{tur:<10} {len(g):>2} soru | eski: {sum(k['eski_dogru'] for k in g):>2} | yeni: {sum(k['yeni_dogru'] for k in g):>2}")


getirme() if "getirme" in sys.argv else modelle()
