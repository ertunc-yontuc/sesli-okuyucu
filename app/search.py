"""Adres yerine konu yazılırsa Türkçe Vikipedi'de arayıp en uygun maddeyi bulur.

Vikipedi'nin herkese açık arama servisi (MediaWiki API) kullanılır; anahtar gerekmez.
Her arama tek istek yapar.
"""
import re
from urllib.parse import quote

import requests

from . import config
from .cache import cache
from .scraper import HEADERS, ScrapeError

WIKI_API = "https://tr.wikipedia.org/w/api.php"


def looks_like_query(text: str) -> bool:
    """'ankara', 'yapay zeka' gibi girişleri arama, 'bbc.com/turkce' gibi girişleri adres sayar."""
    text = text.strip()
    if re.match(r"^https?://", text, re.I):
        return False
    if re.search(r"\s", text):
        return True
    host = text.split("/")[0]
    return "." not in host


def _tr_capitalize(text: str) -> str:
    """Türkçe kurallarıyla ilk harfi büyütür: 'istanbul' -> 'İstanbul', 'ılgaz' -> 'Ilgaz'."""
    if not text:
        return text
    first = {"i": "İ", "ı": "I"}.get(text[0], text[0].upper())
    return first + text[1:]


def wikipedia_search(query: str) -> tuple[str, str]:
    """En uygun Vikipedi maddesinin başlığını ve adresini döndürür."""
    query = " ".join(query.split())
    # Aynı konu yeniden yazılırsa Vikipedi'ye tekrar sorulmaz
    key = "arama:" + query.replace("I", "ı").replace("İ", "i").lower()
    saved = cache.get(key)
    if saved:
        return saved["title"], saved["url"]
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srlimit": 5,
        "srprop": "",
        "format": "json",
        "formatversion": 2,
    }
    try:
        resp = requests.get(WIKI_API, params=params, headers=HEADERS, timeout=config.REQUEST_TIMEOUT)
    except requests.RequestException as exc:
        raise ScrapeError("Arama yapılamadı. İnternet bağlantısını kontrol edin.") from exc
    if resp.status_code == 429:
        raise ScrapeError("Vikipedi şu an çok fazla istek aldığını söylüyor. Bir dakika sonra tekrar deneyin.")
    if not resp.ok:
        raise ScrapeError(f"Arama yapılamadı (Vikipedi {resp.status_code} hatası verdi).")

    titles = [item["title"] for item in resp.json().get("query", {}).get("search", [])]
    if not titles:
        raise ScrapeError(
            f"“{query}” için bir sayfa bulunamadı. Başka bir kelime deneyin ya da bir site adresi yazın."
        )
    # Başlığı yazılanla birebir aynı olan madde varsa onu seç ("kedi" -> "Kedi"), yoksa en alakalısını
    exact = _tr_capitalize(query)
    title = exact if exact in titles else titles[0]
    url = "https://tr.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))
    cache.set(key, {"title": title, "url": url})
    return title, url
