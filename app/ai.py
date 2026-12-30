"""Yapay zekâ ile özetleme, görsel betimleme ve soru-cevap.

Hangi modelin kullanılacağı config.py'de .env dosyasındaki anahtara göre seçilir;
tüm modellerle aynı sohbet arayüzü üzerinden konuşulur.
"""
import base64
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import openai
from openai import OpenAI

from . import config, rag
from .scraper import fetch

log = logging.getLogger("sesli-okuyucu")

_client: OpenAI | None = None

LISTENER_RULES = (
    "Yanıtın, görme engelli bir kullanıcıya sesli olarak okunacak. "
    "Markdown, madde işareti, emoji, tablo veya bağlantı kullanma. "
    "Kısa, açık, akıcı Türkçe cümleler kur. Kısaltmaları açık yaz."
)

# Yapay zekâya doğrudan gönderilebilen görsel türleri ve boyut sınırları
INLINE_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_INLINE_IMAGE_BYTES = 3 * 1024 * 1024
MAX_INLINE_TOTAL_BYTES = 12 * 1024 * 1024


def enabled() -> bool:
    return bool(config.AI_API_KEY)


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        # Yanıt 45 saniyede gelmezse vazgeçilir; özet basit yönteme düşer, sayfa yine açılır
        _client = OpenAI(api_key=config.AI_API_KEY, base_url=config.AI_BASE_URL, timeout=45, max_retries=1)
    return _client


def _complete(messages: list[dict], max_tokens: int) -> str:
    options = {"model": config.AI_MODEL, "messages": messages, "temperature": 0.3}
    # "Düşünen" modellerde düşünme de bu sınırdan yer; sınır konursa cevap yarıda
    # kesilebiliyor. Bu yüzden sınır yalnızca destekleyen sağlayıcıda konur.
    if config.AI_PROVIDER == "OpenAI":
        options["max_tokens"] = max_tokens
    resp = _get_client().chat.completions.create(**options)
    content = (resp.choices[0].message.content or "").strip()
    if not content:
        raise RuntimeError("Yapay zekâ boş bir yanıt döndürdü.")
    return content


def _chat(system: str, user, history: list[dict] | None = None, max_tokens: int = 700) -> str:
    messages = [{"role": "system", "content": system}]
    messages += history or []
    messages.append({"role": "user", "content": user})
    return _complete(messages, max_tokens)


def friendly_error(exc: Exception) -> str:
    """Yapay zekâ hatalarını kullanıcıya okunabilecek Türkçe bir cümleye çevirir."""
    if isinstance(exc, openai.RateLimitError):
        return "Yapay zekânın ücretsiz kullanım sınırı doldu. Biraz bekleyip tekrar deneyin."
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "Yapay zekâ anahtarı geçersiz görünüyor. Anahtarı kontrol edin."
    if isinstance(exc, openai.NotFoundError):
        return "Ayarlardaki model adı bulunamadı. .env dosyasındaki model adını kontrol edin."
    # Gemini geçersiz anahtara 400 döner; açıklama yanıt gövdesindedir
    body = str(getattr(exc, "body", "")) + str(getattr(getattr(exc, "response", None), "text", ""))
    if isinstance(exc, openai.BadRequestError) and ("API key" in body or "API_KEY" in body):
        return "Yapay zekâ anahtarı geçersiz görünüyor. Anahtarı kontrol edin."
    if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
        return "Yapay zekâ servisine ulaşılamadı. İnternet bağlantısını kontrol edin."
    return "Şu an yanıt verilemedi. Biraz sonra tekrar deneyin."


# ---------------------------------------------------------------- özet
def summarize(title: str, text: str) -> tuple[str, bool]:
    """(özet, ayrıntılı özet mi) döndürür. Model yoksa ya da yanıt vermezse basit özet ve False döner."""
    if not enabled():
        return _fallback_summary(text), False
    system = (
        "Sen web sayfalarını görme engelli kullanıcılar için özetleyen bir erişilebilirlik asistanısın. "
        + LISTENER_RULES
    )
    user = (
        f"Sayfa başlığı: {title}\n\n"
        "Aşağıdaki sayfa içeriğinin özünü çıkar. Önce sayfanın ne hakkında olduğunu bir cümleyle söyle, "
        "sonra en önemli bilgileri en fazla iki kısa paragrafta anlat. Reklam, menü ve tekrar eden "
        "kısımları yok say.\n\n"
        f"İçerik:\n{text[: config.MAX_TEXT_CHARS]}"
    )
    try:
        return _chat(system, user), True
    except Exception as exc:  # yapay zekâ çalışmazsa sayfa yine de okunabilsin
        log.warning("Özet çıkarılamadı, basit özete geçiliyor (%s)", type(exc).__name__)
        return _fallback_summary(text), False


# ---------------------------------------------------------------- görseller
def describe_image(alt: str, labels: list[str], objects: list[str], ocr_text: str, page_title: str) -> str:
    """Google Vision etiketlerini anlamlı bir betimleme cümlesine çevirir."""
    if not labels and not objects and not ocr_text:
        return alt or "Bu görsel hakkında bilgi alınamadı."
    if not enabled():
        parts = [alt] if alt else []
        if objects:
            parts.append("Görselde bulunanlar: " + ", ".join(objects))
        return ". ".join(parts) or "Görsel etiketleri: " + ", ".join(labels)
    system = (
        "Sen görselleri görme engelli kullanıcılara betimleyen bir asistansın. "
        "Sana bir görüntü tanıma servisinin İngilizce etiketleri verilecek. Bunları kullanarak görseli "
        "bir veya iki doğal Türkçe cümleyle betimle. Etiketlerde olmayan ayrıntı uydurma; emin olmadığın "
        "şeyi 'muhtemelen' diyerek belirt. " + LISTENER_RULES
    )
    user = (
        f"Görselin bulunduğu sayfa: {page_title}\n"
        f"Sitenin verdiği alternatif metin: {alt or 'yok'}\n"
        f"Etiketler (güven oranıyla): {', '.join(labels) or 'yok'}\n"
        f"Tespit edilen nesneler: {', '.join(objects) or 'yok'}\n"
        f"Görseldeki yazı: {ocr_text or 'yok'}"
    )
    return _chat(system, user, max_tokens=200)


def _download_inline(url: str) -> tuple[str, int] | None:
    """Görseli indirip yapay zekâya gönderilecek base64 veri adresine çevirir."""
    try:
        resp = fetch(url, max_bytes=MAX_INLINE_IMAGE_BYTES)
    except Exception as exc:
        log.info("Görsel indirilemedi %s: %s", url, exc)
        return None
    mime = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in INLINE_IMAGE_TYPES:
        return None
    data = base64.b64encode(resp.content).decode("ascii")
    return f"data:{mime};base64,{data}", len(resp.content)


def describe_images_direct(images: list[dict], page_title: str) -> list[str | None]:
    """Etiketleme servisi yoksa görselleri doğrudan modele gösterip betimletir.

    Ücretsiz kotayı korumak için tüm görseller TEK istekte gönderilir.
    Betimlenemeyen görseller için None döner.
    """
    if not images or not enabled():
        return [None] * len(images)

    with ThreadPoolExecutor(max_workers=4) as pool:
        downloads = list(pool.map(lambda img: _download_inline(img["src"]), images))

    content: list[dict] = []
    numbers: list[int] = []  # isteğe giren görsellerin sıra numaraları (1'den başlar)
    total = 0
    for i, (img, item) in enumerate(zip(images, downloads), start=1):
        if item is None or total + item[1] > MAX_INLINE_TOTAL_BYTES:
            continue
        total += item[1]
        numbers.append(i)
        content.append({"type": "text", "text": f"Görsel {i} (sitenin açıklaması: {img.get('alt') or 'yok'})"})
        content.append({"type": "image_url", "image_url": {"url": item[0]}})
    if not numbers:
        return [None] * len(images)

    system = (
        "Sen görselleri görme engelli kullanıcılara betimleyen bir asistansın. Her görseli bir veya iki "
        "doğal Türkçe cümleyle betimle: neler ya da kimler var, ne yapılıyor, varsa görseldeki önemli yazı. "
        "Göremediğin ayrıntıyı uydurma; emin olmadığın şeyi 'muhtemelen' diyerek belirt. " + LISTENER_RULES
    )
    intro = (
        f"Görsellerin bulunduğu sayfa: {page_title}\n"
        f"Aşağıda numaralı {len(numbers)} görsel var. Her görsel için tam olarak bir satır yaz ve satıra "
        "görselin numarasıyla başla, örneğin '3: Bir kedi pencerede oturuyor.' Başka hiçbir şey yazma."
    )
    reply = _chat(system, [{"type": "text", "text": intro}, *content], max_tokens=120 * len(numbers) + 100)

    found: dict[int, str] = {}
    for line in reply.splitlines():
        match = re.match(r"\s*(?:Görsel\s*)?(\d+)\s*[:.)\-–]\s*(.+)", line)
        if match and int(match.group(1)) in numbers:
            found[int(match.group(1))] = match.group(2).strip()
    return [found.get(i) for i in range(1, len(images) + 1)]


# ---------------------------------------------------------------- soru-cevap
def _search_words(question: str, previous: str, page: dict) -> str:
    """Yabancı dildeki sayfada arama yapabilmek için soruyu sayfanın diline çevirtir."""
    system = (
        "Verilen soruyu, örnek metnin dilinde arama kelimelerine çevir. Önemli kelimelerin eş anlamlılarını da "
        "ekle. En fazla on iki kelimeyi boşlukla ayırarak tek satırda yaz, başka hiçbir şey yazma."
    )
    user = f"Örnek metin: {page['title']}. {page['text'][:300]}\n\nÖnceki soru: {previous or 'yok'}\nSoru: {question}"
    try:
        return f"{question} {_chat(system, user, max_tokens=60)}"
    except Exception as exc:
        log.warning("Soru çevrilemedi (%s)", type(exc).__name__)
        return question


def answer(question: str, page: dict, history: list[dict]) -> str:
    if not enabled():
        return "Soru-cevap için anahtar tanımlı değil. Anahtarı .env dosyasına ekleyin."
    # Uzun sayfada metnin tamamı yerine soruya en yakın bölümler gönderilir
    previous = next((str(h.get("content", "")) for h in reversed(history) if h.get("role") == "user"), "")
    query = question
    if len(page["text"]) > config.MAX_TEXT_CHARS and not rag.turkce_mi(page["text"]):
        query = _search_words(question, previous, page)
    text = rag.ilgili_metin(query, page["text"], previous, config.MAX_TEXT_CHARS)
    whole = len(text) == len(page["text"])
    images = "\n".join(f"Görsel {i + 1}: {img['description']}" for i, img in enumerate(page.get("images", [])))
    system = (
        "Sen görme engelli bir kullanıcının bir web sayfası hakkındaki sorularını yanıtlayan sesli bir asistansın. "
        "Yalnızca aşağıdaki sayfa içeriğine dayan. Cevap sayfada yoksa bunu açıkça söyle. "
        "Cevabın kısa olsun, en fazla dört cümle. " + LISTENER_RULES + "\n\n"
        f"Sayfa başlığı: {page['title']}\n"
        f"Sayfa adresi: {page['url']}\n\n"
        f"Özet:\n{page['summary']}\n\n"
        f"Görseller:\n{images or 'Sayfada betimlenmiş görsel yok.'}\n\n"
        + ("Sayfanın tam metni:\n" if whole else
           "Sayfa uzun olduğu için başı ve soruyla en ilgili bölümleri ([...] atlanan yerleri gösterir):\n")
        + text
    )
    # Son birkaç konuşma turunu bağlam olarak ekle
    safe_history = [
        {"role": h["role"], "content": str(h["content"])[:1000]}
        for h in history[-6:]
        if h.get("role") in ("user", "assistant")
    ]
    try:
        return _chat(system, question, safe_history, max_tokens=350)
    except Exception as exc:
        log.warning("Soru yanıtlanamadı (%s)", type(exc).__name__)
        return friendly_error(exc)


def _fallback_summary(text: str) -> str:
    """Yapay zekâ yoksa ilk dolu paragrafların ilk cümlelerini döndürür (basit çıkarımsal özet).

    Başlık, menü ve "Sayfa sürüm durumu" gibi kısa satırlar atlanır.
    """
    paragraphs = [p.strip() for p in text.split("\n") if len(p.strip()) >= 80]
    parts = []
    for paragraph in paragraphs[:3]:
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        parts.append(" ".join(sentences[:2]))
    return "\n".join(parts) or text[:600]
