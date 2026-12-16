"""Metni doğal sese ve sesi metne çevirir; sağlayıcı config.py'de seçilir."""
import base64
import io
import threading
import time
import wave
from collections import OrderedDict
from xml.sax.saxutils import escape

import requests

from . import config


class TTSQuotaError(Exception):
    """Ücretsiz seslendirme kotası doldu."""


_audio_cache: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
_cache_lock = threading.Lock()
_quota_until = 0.0  # kota dolunca bu zamana kadar ses servisine istek atılmaz


def speak(text: str) -> tuple[bytes, str]:
    """Metni seçili doğal sesle seslendirir: (ses baytları, MIME türü).

    Aynı metin bellekte saklanır; tekrar okunduğunda kotadan harcanmaz.
    """
    global _quota_until
    text = text.strip()[:5000]
    key = f"{config.TTS_PROVIDER}:{text}"
    with _cache_lock:
        if key in _audio_cache:
            _audio_cache.move_to_end(key)
            return _audio_cache[key]
    if config.TTS_PROVIDER == "Azure":
        result = (text_to_speech(text), "audio/mpeg")
    elif config.TTS_PROVIDER == "Piper":
        result = (piper_text_to_speech(text), "audio/wav")
    else:
        if time.time() < _quota_until:
            raise TTSQuotaError("Ses kotası dolu.")
        try:
            result = (gemini_text_to_speech(text), "audio/wav")
        except TTSQuotaError:
            _quota_until = time.time() + 10 * 60  # 10 dakika tarayıcı sesiyle devam
            raise
    with _cache_lock:
        _audio_cache[key] = result
        while len(_audio_cache) > 300:
            _audio_cache.popitem(last=False)
    return result


_piper_voice = None
_piper_lock = threading.Lock()


def _get_piper():
    """Piper ses modelini ilk kullanımda bir kez yükler (yaklaşık 2 saniye)."""
    global _piper_voice
    if _piper_voice is None:
        from piper_tts import PiperVoice

        _piper_voice = PiperVoice.load(str(config.PIPER_MODEL))
    return _piper_voice


def warm_up_piper() -> None:
    """Sunucu açılırken modeli yükleyip kısa bir cümle okutur; ilk okuma beklemesin."""
    if config.TTS_PROVIDER == "Piper":
        piper_text_to_speech("Hazır.")


def piper_text_to_speech(text: str) -> bytes:
    """Metni bilgisayarda çalışan Piper sinir ağı modeliyle WAV'a çevirir (ücretsiz, sınırsız)."""
    buf = io.BytesIO()
    with _piper_lock:  # model aynı anda tek metin okur
        voice = _get_piper()
        with wave.open(buf, "wb") as wav:
            voice.synthesize_wav(text, wav)
    return buf.getvalue()


def gemini_text_to_speech(text: str) -> bytes:
    """Metni Gemini'nin konuşma modeliyle WAV'a çevirir (ücretsiz anahtarla çalışır)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_TTS_MODEL}:generateContent"
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config.GEMINI_VOICE}}},
        },
    }
    resp = requests.post(
        url,
        headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
        json=body,
        timeout=60,
    )
    if resp.status_code == 429:
        raise TTSQuotaError("Ses kotası doldu.")
    resp.raise_for_status()
    part = resp.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
    pcm = base64.b64decode(part["data"])  # 24 kHz, 16 bit, tek kanal ham ses
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(pcm)
    return buf.getvalue()


def text_to_speech(text: str) -> bytes:
    """Metni Azure'un doğal sesiyle MP3'e çevirir."""
    url = f"https://{config.AZURE_SPEECH_REGION}.tts.speech.microsoft.com/cognitiveservices/v1"
    ssml = (
        f'<speak version="1.0" xml:lang="{config.SPEECH_LANGUAGE}">'
        f'<voice name="{config.AZURE_VOICE}">{escape(text[:5000])}</voice>'
        "</speak>"
    )
    resp = requests.post(
        url,
        headers={
            "Ocp-Apim-Subscription-Key": config.AZURE_SPEECH_KEY,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
            "User-Agent": "sesli-web-okuyucu",
        },
        data=ssml.encode("utf-8"),
        timeout=30,
    )
    resp.raise_for_status()
    return resp.content


def speech_to_text(wav_bytes: bytes) -> str:
    """16 kHz mono WAV kaydını Türkçe metne çevirir."""
    url = (
        f"https://{config.AZURE_SPEECH_REGION}.stt.speech.microsoft.com"
        "/speech/recognition/conversation/cognitiveservices/v1"
    )
    resp = requests.post(
        url,
        params={"language": config.SPEECH_LANGUAGE, "format": "simple"},
        headers={
            "Ocp-Apim-Subscription-Key": config.AZURE_SPEECH_KEY,
            "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
            "Accept": "application/json",
        },
        data=wav_bytes,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("RecognitionStatus") != "Success":
        return ""
    return data.get("DisplayText", "").strip()
