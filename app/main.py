"""Sesli Web Okuyucu: FastAPI sunucusu."""
import hashlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, config, fonem, ornekler, search, speech, vision
from .cache import cache
from .pdf import pdf_oku
from .scraper import ScrapeError, normalize_url, scrape
from .sinir import sinir

# Kütüphaneler yalnızca uyarı ve hataları yazar (dış servis adresleri konsola düşmez);
# uygulamanın kendi kayıtları ("okuyucu" ile başlayanlar) bilgi düzeyinde kalır.
logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("okuyucu").setLevel(logging.INFO)
log = logging.getLogger("okuyucu")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Sesli Web Okuyucu")


@app.on_event("startup")
def _warm_up():
    # Ses modelini ve örnek sayfaları arka planda hazırla; sunucu beklemeden açılır
    threading.Thread(target=speech.warm_up_piper, daemon=True).start()
    ornekler.baslat(analyze_page)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def no_stale_files(request: Request, call_next):
    """Tarayıcı sayfayı ve dosyaları her açılışta kontrol etsin; güncellemeler hemen görünsün."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
        # Tarayıcıda üretilen ses birden çok işlemci çekirdeği kullanabilsin (yaklaşık iki kat hız)
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Embedder-Policy"] = "credentialless"
    return response


def limit(request: Request, name: str, per_visitor: int, total: int | None = None) -> None:
    """Dakikalık sınır aşıldıysa 429 döndürür. `total`, bütün ziyaretçiler için ortak sınırdır."""
    visitor = request.client.host if request.client else "?"
    if config.ON_RENDER:  # Render'da istekler aracı sunucudan gelir; ziyaretçinin adresi başlıkta yazar
        visitor = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", visitor).split(",")[0].strip()
    wait = sinir.izin(f"{name}:{visitor}", per_visitor)
    if not wait and total:
        wait = sinir.izin(f"{name}:*", total)
    if wait:
        raise HTTPException(
            status_code=429,
            detail=f"Çok sık istek gönderildi. {wait} saniye sonra tekrar deneyin.",
            headers={"Retry-After": str(wait)},
        )


class AnalyzeRequest(BaseModel):
    url: str = Field(..., min_length=2, max_length=2000)  # site adresi ya da aranacak konu


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)


class AskRequest(BaseModel):
    url: str = Field(..., min_length=2, max_length=2000)
    question: str = Field(..., min_length=1, max_length=1000)
    history: list[dict] = Field(default=[], max_length=200)


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/durum")
def status():
    # Sunucu ses üretmiyorsa doğal sesi ziyaretçinin tarayıcısı üretir
    browser_voice = not config.TTS_PROVIDER and fonem.var_mi()
    return {**config.service_status(), "browser_voice": browser_voice, "cache": cache.backend}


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


_page_locks: dict[str, threading.Lock] = {}
_page_locks_guard = threading.Lock()


def analyze_page(url: str) -> tuple[dict, bool]:
    """Önbellekte varsa onu, yoksa sayfayı tarayıp işlenmiş halini döndürür."""
    cached = cache.get(url)
    if cached:
        return cached, True
    # Aynı sayfa aynı anda iki kez istenirse ikincisi birincinin sonucunu bekler
    with _page_locks_guard:
        if len(_page_locks) > 1000:
            _page_locks.clear()
        lock = _page_locks.setdefault(url, threading.Lock())
    with lock:
        cached = cache.get(url)
        if cached:
            return cached, True
        return process_page(scrape(url), url), False


def process_page(page: dict, key: str) -> dict:
    """Sayfayı özetler, görsellerini betimler ve önbelleğe yazar."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        summary_future = pool.submit(ai.summarize, page["title"], page["text"])
        if config.GOOGLE_VISION_API_KEY or not ai.enabled():
            images = list(pool.map(lambda img: _describe(img, page["title"]), page["images"]))
        else:
            images = _describe_direct(page["images"], page["title"])
        summary, smart = summary_future.result()

    result = {**page, "summary": summary, "smart_summary": smart, "images": images, "saved_at": time.time()}
    # Özet modelsiz çıktıysa kısa süre sakla ki az sonra yeniden denenebilsin
    ttl = config.CACHE_TTL_SECONDS if smart or not ai.enabled() else min(120, config.CACHE_TTL_SECONDS)
    cache.set(key, result, ttl)
    if page["url"] != key:  # yönlendirme olduysa son adresi de önbelleğe al
        cache.set(page["url"], result, ttl)
    return result


def page_response(page: dict, from_cache: bool, found: dict | None = None) -> dict:
    return {
        "url": page["url"],
        "title": page["title"],
        "kind": page.get("kind", "web"),
        "summary": page["summary"],
        "smart_summary": bool(page.get("smart_summary")),  # False: basit (yedek) özet
        "images": [{"src": i["src"], "alt": i["alt"], "description": i["description"]} for i in page["images"]],
        "cached": from_cache,
        "search": found,
    }


@app.post("/api/analiz")
def analyze(req: AnalyzeRequest, request: Request):
    limit(request, "analiz", 12, 40)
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
    return page_response(page, from_cache, found)


@app.post("/api/pdf")
async def upload_pdf(request: Request):
    """Bilgisayardan seçilen PDF'i okur. Dosya diske yazılmaz, metni yalnızca önbellek süresince tutulur."""
    limit(request, "pdf", 6, 20)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > config.MAX_PDF_BYTES:
            raise HTTPException(status_code=413, detail="PDF çok büyük. En fazla 10 megabayt olabilir.")
    name = unquote(request.headers.get("x-dosya-adi", ""))

    def work() -> tuple[dict, bool]:
        key = "belge:" + hashlib.sha256(data).hexdigest()
        cached = cache.get(key)
        if cached:
            return cached, True
        doc = pdf_oku(bytes(data), name)
        page = {"url": key, "title": doc["title"], "text": doc["text"][: config.MAX_PAGE_CHARS],
                "images": [], "kind": "pdf"}
        return process_page(page, key), False

    try:
        page, from_cache = await run_in_threadpool(work)
    except ScrapeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        log.warning("PDF hatası (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="PDF işlenirken bir hata oluştu. Tekrar deneyin.")
    return page_response(page, from_cache)


@app.post("/api/sor")
def ask(req: AskRequest, request: Request):
    limit(request, "sor", 20, 60)
    try:
        if req.url.startswith("belge:"):
            page = cache.get(req.url)
            if not page:
                raise ScrapeError("Belgenin saklama süresi doldu. PDF'i yeniden yükleyin.")
        else:
            page, _ = analyze_page(normalize_url(req.url))
        reply = ai.answer(req.question, page, req.history)
    except ScrapeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        log.warning("Soru-cevap hatası (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Soru yanıtlanamadı. Tekrar deneyin.")
    return {"answer": reply}


@app.post("/api/seslendir")
def tts(req: TTSRequest, request: Request):
    limit(request, "ses", 120)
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


@app.post("/api/fonem")
def phonemes(req: TTSRequest, request: Request):
    """Tarayıcıda çalışan ses modeli için metni ses birimlerine çevirir."""
    limit(request, "fonem", 180)
    if not fonem.var_mi():
        raise HTTPException(status_code=503, detail="Doğal ses kullanılamıyor.")
    return {"sentences": fonem.cevir(req.text)}


@app.post("/api/dinle")
async def stt(request: Request):
    limit(request, "dinle", 20)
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
