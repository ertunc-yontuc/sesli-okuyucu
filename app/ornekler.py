"""Ana sayfadaki örnekleri önceden işler; tıklandığında beklemeden açılırlar.

Sonuçlar diske de yazılır: uygulama 3 saat içinde yeniden açılırsa kota harcanmaz.
"""
import json
import logging
import threading
import time

from . import config
from .cache import cache

log = logging.getLogger("okuyucu")
ORNEKLER = [
    "https://tr.wikipedia.org/wiki/Yapay_zek%C3%A2",
    "https://www.bbc.com/turkce",
    "https://tr.wikipedia.org/wiki/Ankara",
    "https://www.python.org/about/",
]
DOSYA = config.BASE_DIR / "onbellek" / "ornekler.json"


def _diskten() -> None:
    try:
        kayitlar = json.loads(DOSYA.read_text(encoding="utf-8"))
        for url, (bitis, sayfa) in kayitlar.items():
            kalan = int(bitis - time.time())
            if url in ORNEKLER and kalan > 60:
                cache.set(url, sayfa, kalan)
    except FileNotFoundError:
        pass
    except Exception as exc:
        log.warning("Kayıtlı örnekler okunamadı (%s)", type(exc).__name__)


def _diske(kayitlar: dict) -> None:
    try:
        DOSYA.parent.mkdir(exist_ok=True)
        DOSYA.write_text(json.dumps(kayitlar, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        log.warning("Örnekler kaydedilemedi (%s)", type(exc).__name__)


def _dongu(analiz) -> None:
    _diskten()
    while True:
        kayitlar, yeni = {}, False
        for url in ORNEKLER:
            try:
                if not cache.get(url):
                    yeni = True
                    analiz(url)
                    time.sleep(8)  # kullanıcı isteklerine de kota kalsın
                sayfa = cache.get(url)
                if sayfa and sayfa.get("smart_summary"):
                    kayitlar[url] = (sayfa["saved_at"] + config.CACHE_TTL_SECONDS, sayfa)
            except Exception as exc:
                log.warning("Örnek hazırlanamadı: %s (%s)", url, type(exc).__name__)
        if yeni:
            _diske(kayitlar)
        time.sleep(600)


def baslat(analiz) -> None:
    if config.ORNEK_HAZIRLA:
        threading.Thread(target=_dongu, args=(analiz,), daemon=True).start()
