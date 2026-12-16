"""Sesli Web Okuyucu: FastAPI sunucusu."""
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, config, search, speech, vision
from .cache import cache
from .scraper import ScrapeError, normalize_url, scrape

# Kütüphaneler yalnızca uyarı ve hataları yazar (dış servis adresleri konsola düşmez);
# uygulamanın kendi kayıtları ("okuyucu" ile başlayanlar) bilgi düzeyinde kalır.
logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("okuyucu").setLevel(logging.INFO)
log = logging.getLogger("okuyucu")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Sesli Web Okuyucu")


@app.on_event("startup")
def _warm_up():
    # Ses modelini arka planda hazırla; sunucu beklemeden açılır
    import threading

    threading.Thread(target=speech.warm_up_piper, daemon=True).start()
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def no_stale_files(request: Request, call_next):
    """Tarayıcı sayfayı ve dosyaları her açılışta kontrol etsin; güncellemeler hemen görünsün."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


class AnalyzeRequest(BaseModel):
    url: str = Field(..., min_length=2, max_length=2000)  # site adresi ya da aranacak konu


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)


class AskRequest(BaseModel):
    url: str
    question: str = Field(..., min_length=1, max_length=1000)
    history: list[dict] = []


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/durum")
def status():
    return {**config.service_status(), "cache": cache.backend}


def _describe(image: dict, page_title: str) -> dict:
    try:
        tags = vision.analyze_image(image["src"])
        description = ai.describe_image(image["alt"], tags["labels"], tags["objects"], tags["text"], page_title)
    except Exception as exc:
        log.warning("Görsel betimlenemedi %s (%s)", image["src"], type(exc).__name__)
        tags = {"labels": [], "objects": [], "text": ""}
        description = image["alt"] or "Bu görsel analiz edilemedi."
    return {**image, **tags, "description": description}


def _describe_direct(images: list[dict], page_title: str) -> list[dict]:
    """Etiketleme servisi yoksa görselleri tek istekte doğrudan modele betimletir."""
    try:
        descriptions = ai.describe_images_direct(images, page_title)
    except Exception as exc:
        log.warning("Görseller betimlenemedi (%s)", type(exc).__name__)
        descriptions = [None] * len(images)
    return [
        {**img, "labels": [], "objects": [], "text": "",
         "description": desc or img["alt"] or "Bu görsel analiz edilemedi."}
        for img, desc in zip(images, descriptions)
    ]


def analyze_page(url: str) -> tuple[dict, bool]:
    """Önbellekte varsa onu, yoksa sayfayı tarayıp işlenmiş halini döndürür."""
    cached = cache.get(url)
    if cached:
        return cached, True

    page = scrape(url)
    with ThreadPoolExecutor(max_workers=4) as pool:
        summary_future = pool.submit(ai.summarize, page["title"], page["text"])
        if config.GOOGLE_VISION_API_KEY or not ai.enabled():
            images = list(pool.map(lambda img: _describe(img, page["title"]), page["images"]))
        else:
            images = _describe_direct(page["images"], page["title"])
        summary, smart = summary_future.result()

    result = {**page, "summary": summary, "smart_summary": smart, "images": images}
    cache.set(url, result)
    if page["url"] != url:  # yönlendirme olduysa son adresi de önbelleğe al
        cache.set(page["url"], result)
    return result, False


@app.post("/api/analiz")
def analyze(req: AnalyzeRequest):
    found = None
    try:
        text = req.url.strip()
        if search.looks_like_query(text):
            # Adres değil konu yazılmış: Vikipedi'de en uygun maddeyi bul
            title, url = search.wikipedia_search(text)
            found = {"query": text, "source": "Vikipedi", "title": title}
        else:
            url = normalize_url(text)
        page, from_cache = analyze_page(url)
    except ScrapeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        log.warning("Analiz hatası (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Sayfa işlenirken bir hata oluştu. Tekrar deneyin.")
    return {
        "url": page["url"],
        "title": page["title"],
        "summary": page["summary"],
        "smart_summary": bool(page.get("smart_summary")),  # False: basit (yedek) özet
        "images": [{"src": i["src"], "alt": i["alt"], "description": i["description"]} for i in page["images"]],
        "cached": from_cache,
        "search": found,
    }


@app.post("/api/sor")
def ask(req: AskRequest):
    url = normalize_url(req.url)
    try:
        page, _ = analyze_page(url)
        reply = ai.answer(req.question, page, req.history)
    except ScrapeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        log.warning("Soru-cevap hatası (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Soru yanıtlanamadı. Tekrar deneyin.")
    return {"answer": reply}


@app.post("/api/seslendir")
def tts(req: TTSRequest):
    if not config.TTS_PROVIDER:
        raise HTTPException(status_code=503, detail="Doğal ses için anahtar tanımlı değil.")
    try:
        audio, media_type = speech.speak(req.text)
    except speech.TTSQuotaError:
        raise HTTPException(status_code=429, detail="Ücretsiz ses kotası doldu, tarayıcı sesine geçildi.")
    except Exception as exc:
        log.warning("Seslendirme hatası (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Seslendirme başarısız.")
    return Response(content=audio, media_type=media_type)


@app.post("/api/dinle")
async def stt(request: Request):
    if not config.AZURE_SPEECH_KEY:
        raise HTTPException(status_code=503, detail="Sesli soru için anahtar tanımlı değil.")
    audio = await request.body()
    if not audio or len(audio) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Ses kaydı boş ya da çok uzun.")
    try:
        text = speech.speech_to_text(audio)
    except Exception as exc:
        log.warning("Ses tanıma hatası (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Ses anlaşılamadı.")
    return {"text": text}
