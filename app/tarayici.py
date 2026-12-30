"""İçeriğini JavaScript ile yükleyen siteleri görünmez bir tarayıcıda açıp son halini okur.

İsteğe bağlıdır: playwright kütüphanesi ve bilgisayarda kurulu Edge ya da Chrome gerekir.
Bunlar yoksa (ör. ücretsiz bulut sunucusunda) uygulama yalnızca ilk HTML'i okur.
"""
import logging
import os
import threading

log = logging.getLogger("okuyucu")
_tek_sefer = threading.Semaphore(1)  # aynı anda tek tarayıcı açılsın, bellek dolmasın
_ACIK = os.getenv("TARAYICI_ILE_OKU", "1").strip() != "0"


def kullanilabilir() -> bool:
    if not _ACIK:
        return False
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    return True


def _baslat(p):
    for kanal in ("msedge", "chrome", None):
        try:
            return p.chromium.launch(channel=kanal, headless=True, args=["--mute-audio"])
        except Exception:
            continue
    raise RuntimeError("Edge ya da Chrome bulunamadı.")


def html_al(url: str, denetle) -> tuple[str, str] | None:
    """(html, son adres) döndürür; açılamazsa None. `denetle` yerel adreslerde hata fırlatır."""
    if not kullanilabilir() or not _tek_sefer.acquire(timeout=20):
        return None
    try:
        from playwright.sync_api import sync_playwright

        izinli: dict[str, bool] = {}

        def yonlendir(route) -> None:
            istek = route.request
            kok = "/".join(istek.url.split("/", 3)[:3])
            if kok not in izinli:
                try:
                    denetle(istek.url)
                    izinli[kok] = True
                except Exception:
                    izinli[kok] = False
            # Yalnızca metin gerekiyor; görsel, yazı tipi ve video indirilmez
            if not izinli[kok] or istek.resource_type in ("image", "media", "font"):
                route.abort()
            else:
                route.continue_()

        with sync_playwright() as p:
            tarayici = _baslat(p)
            try:
                baglam = tarayici.new_context(locale="tr-TR", service_workers="block", accept_downloads=False)
                sayfa = baglam.new_page()
                sayfa.route("**/*", yonlendir)
                sayfa.goto(url, wait_until="domcontentloaded", timeout=20000)
                try:
                    sayfa.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    pass  # sürekli veri çeken siteler hiç durulmaz
                denetle(sayfa.url)
                return sayfa.content(), sayfa.url
            finally:
                tarayici.close()
    except Exception as exc:
        log.warning("Sayfa tarayıcıyla açılamadı (%s)", type(exc).__name__)
        return None
    finally:
        _tek_sefer.release()
