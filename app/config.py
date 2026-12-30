"""Uygulama ayarları: tüm anahtarlar .env dosyasından okunur."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Yapay zekâ (özetleme, görsel betimleme, soru-cevap).
# İki seçenek var; ikisi de aynı OpenAI kütüphanesiyle konuşur:
#   - OpenAI: ücretli.
#   - Google Gemini: Google AI Studio'dan kartsız, ücretsiz anahtar alınır.
#     Google'ın OpenAI uyumlu adresi kullanılır.
# İki anahtar da yazılmışsa OpenAI kullanılır.
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# "gemini-flash-lite-latest", Google'ın en yeni Flash-Lite modeline yönlendirdiği takma addır.
# Lite model bir sayfayı 1-2 saniyede özetliyor; büyük Flash modeli ücretsiz katmanda
# bir dakikadan uzun sürebiliyor. Ücretsiz kullanım sınırı da Lite modelde daha geniş.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

if OPENAI_API_KEY:
    AI_PROVIDER, AI_API_KEY, AI_MODEL, AI_BASE_URL = "OpenAI", OPENAI_API_KEY, OPENAI_MODEL, None
elif GEMINI_API_KEY:
    AI_PROVIDER, AI_API_KEY, AI_MODEL, AI_BASE_URL = "Gemini", GEMINI_API_KEY, GEMINI_MODEL, GEMINI_BASE_URL
else:
    AI_PROVIDER, AI_API_KEY, AI_MODEL, AI_BASE_URL = "", "", "", None

# Azure Speech (metni sese / sesi metne çevirme)
AZURE_SPEECH_KEY = os.getenv("AZURE_SPEECH_KEY", "")
AZURE_SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION", "westeurope")
AZURE_VOICE = os.getenv("AZURE_VOICE", "tr-TR-EmelNeural")
SPEECH_LANGUAGE = os.getenv("SPEECH_LANGUAGE", "tr-TR")

# Google Cloud Vision (görsellerdeki nesneleri etiketleme)
GOOGLE_VISION_API_KEY = os.getenv("GOOGLE_VISION_API_KEY", "")

# Redis önbellek: 3 saat = 10800 saniye
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", str(3 * 60 * 60)))

# Tarama sınırları
MAX_IMAGES = int(os.getenv("MAX_IMAGES", "6"))
MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "15000"))   # modele tek seferde gönderilen en uzun metin
MAX_PAGE_CHARS = int(os.getenv("MAX_PAGE_CHARS", "400000"))  # sayfadan saklanan en uzun metin (sorular için)
ON_RENDER = bool(os.getenv("RENDER"))  # Render bu değişkeni kendisi tanımlar
ORNEK_HAZIRLA = os.getenv("ORNEK_HAZIRLA", "1").strip() != "0"  # ana sayfadaki örnekleri önceden işle
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024
REQUEST_TIMEOUT = 15


# Doğal ses sırası: Azure anahtarı varsa Azure; yoksa bilgisayarda çalışan Piper
# (ücretsiz, sınırsız, internetsiz); o da yoksa Gemini'nin konuşma modeli (günde ~10 istek).
GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Kore")
PIPER_MODEL = Path(os.getenv("PIPER_MODEL", str(BASE_DIR / "sesler" / "tr_TR-dfki-medium.onnx")))


def _piper_ready() -> bool:
    if not PIPER_MODEL.is_file():
        return False
    try:
        import piper_tts  # noqa: F401
    except ImportError:
        return False
    return True


if AZURE_SPEECH_KEY:
    TTS_PROVIDER = "Azure"
elif _piper_ready():
    TTS_PROVIDER = "Piper"
elif GEMINI_API_KEY:
    TTS_PROVIDER = "Gemini"
else:
    TTS_PROVIDER = ""

# Sunucu yavaşsa (ör. ücretsiz bulut sunucusu) okumayı ziyaretçinin tarayıcısına bırakmak için:
# SES=tarayici  -> sunucu ses üretmez; tarayıcının en doğal Türkçe sesi kullanılır.
if os.getenv("SES", "").strip().lower() == "tarayici":
    TTS_PROVIDER = ""


def service_status() -> dict:
    """Hangi dış servislerin yapılandırıldığını döndürür."""
    return {
        "ai": bool(AI_API_KEY),          # özet, görsel betimleme, soru-cevap
        "voice_quota": TTS_PROVIDER in ("Azure", "Gemini"),  # kısa bildirimler kotayı harcamasın
        "voice": bool(TTS_PROVIDER),     # doğal okuma sesi
        "listen": bool(AZURE_SPEECH_KEY),  # sunucuda ses tanıma
    }
