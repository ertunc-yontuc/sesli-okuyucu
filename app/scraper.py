"""Beautiful Soup ile sayfadaki metni ve görselleri çıkarır."""
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from . import config

# Uygulama kendini olduğu gibi tanıtır. Tarayıcı taklidi yapan istekler
# Vikipedi gibi sitelerde "otomatik istek" sayılıp 429 hatasıyla engelleniyor.
HEADERS = {
    "User-Agent": (
        f"SesliWebOkuyucu/1.0 (erisilebilirlik ders projesi; ekran okuyucu) "
        f"python-requests/{requests.__version__}"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
}

# Okunacak içeriğe katkısı olmayan etiketler
NOISE_TAGS = ["script", "style", "noscript", "svg", "iframe", "form", "nav", "footer", "aside", "button"]
TEXT_TAGS = ["h1", "h2", "h3", "h4", "p", "li", "blockquote", "td", "figcaption"]


class ScrapeError(Exception):
    pass


def normalize_url(url: str) -> str:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url


def _ensure_public(url: str) -> None:
    """Yerel ağdaki adreslerin taranmasını engeller (SSRF koruması)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ScrapeError("Geçersiz adres. Lütfen http veya https ile başlayan bir site adresi verin.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        raise ScrapeError("Site adresi bulunamadı. Adresi kontrol edin.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ScrapeError("Yerel ağ adresleri taranamaz.")


def fetch(url: str, max_bytes: int | None = None) -> requests.Response:
    _ensure_public(url)
    resp = requests.get(url, headers=HEADERS, timeout=config.REQUEST_TIMEOUT, stream=max_bytes is not None)
    resp.raise_for_status()
    if max_bytes is not None:
        content = resp.raw.read(max_bytes + 1, decode_content=True)
        if len(content) > max_bytes:
            raise ScrapeError("Dosya çok büyük.")
        resp._content = content
    return resp


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _tidy(text: str) -> str:
    """Sesli okumayı bozan kalıntıları temizler: [5] gibi kaynak numaraları, noktalama boşlukları."""
    text = re.sub(r"\[\s*(\d+|[a-z]|not \d+|kaynak belirtilmeli|citation needed)\s*\]", "", text, flags=re.I)
    text = re.sub(r"\s+([,.;:!?)\]])", r"\1", text)      # "zekâ , AI )" -> "zekâ, AI)"
    text = re.sub(r"([(\[])\s+", r"\1", text)            # "( İngilizce" -> "(İngilizce"
    text = re.sub(r"(\w)\s+'(\w{1,4})\b", r"\1'\2", text)  # "Devrimi 'nin" -> "Devrimi'nin"
    return re.sub(r"\s{2,}", " ", text).strip()


def scrape(url: str) -> dict:
    """Sayfayı indirir; başlık, düz metin ve görsel listesini döndürür."""
    try:
        resp = fetch(url)
    except ScrapeError:
        raise
    except requests.RequestException as exc:
        raise ScrapeError(f"Sayfa açılamadı: {exc}") from exc

    if "html" not in resp.headers.get("Content-Type", "html"):
        raise ScrapeError("Bu adres bir web sayfası değil.")

    resp.encoding = resp.apparent_encoding or resp.encoding
    soup = BeautifulSoup(resp.text, "html.parser")

    title = _clean(soup.title.get_text()) if soup.title else urlparse(url).hostname

    # Görselleri gürültü temizliğinden önce topla (figure/aside içindekiler de olabilir)
    images = _extract_images(soup, resp.url)

    for tag in soup(NOISE_TAGS):
        tag.decompose()

    root = _main_content(soup)
    parts: list[str] = []
    seen: set[str] = set()
    for el in root.find_all(TEXT_TAGS):
        text = _tidy(_clean(el.get_text(" ")))
        if len(text) < 25 and not el.name.startswith("h"):
            continue  # çok kısa menü/etiket parçaları
        if el.name in ("li", "td") and _link_density(el, text) > 0.6:
            continue  # neredeyse tamamı bağlantı olan liste öğeleri (menü, dil listesi)
        if text and text not in seen:
            seen.add(text)
            parts.append(text)
    text = "\n".join(parts) or _clean(root.get_text(" "))

    if len(text) < 50:
        raise ScrapeError(
            "Sayfada okunabilir metin bulunamadı. Site içeriğini JavaScript ile yüklüyor olabilir."
        )

    return {
        "url": resp.url,
        "title": title,
        "text": text[: config.MAX_TEXT_CHARS],
        "images": images,
    }


def _link_density(el, text: str) -> float:
    link_chars = sum(len(_clean(a.get_text(" "))) for a in el.find_all("a"))
    return link_chars / max(len(text), 1)


def _main_content(soup: BeautifulSoup):
    """En çok paragraf metnini barındıran bloğu ana içerik sayar (basit 'readability' yaklaşımı)."""
    scores: dict[int, tuple[float, object]] = {}
    total = 0
    for p in soup.find_all("p"):
        length = len(_clean(p.get_text(" ")))
        if length < 40:
            continue
        total += length
        # Paragrafın ebeveyni tam puan, büyük ebeveyni yarım puan alır;
        # böylece bölümlere ayrılmış makalelerde tüm bölümleri kapsayan blok kazanır.
        for node, weight in ((p.parent, 1.0), (p.parent.parent if p.parent else None, 0.5)):
            if node is None or node.name in ("body", "html", "[document]"):
                continue
            score, _ = scores.get(id(node), (0.0, node))
            scores[id(node)] = (score + length * weight, node)
    if scores:
        best_score, best = max(scores.values(), key=lambda item: item[0])
        best_text = sum(len(_clean(p.get_text(" "))) for p in best.find_all("p"))
        # Seçilen blok sayfadaki metnin çoğunu içermiyorsa (ana sayfa, haber listesi) tüm sayfayı kullan
        if best_score >= 300 and best_text >= 0.5 * total:
            return best
    return soup.find("article") or soup.find("main") or soup.body or soup


def _caption(img) -> str:
    """Görselin alt metni yoksa çevresindeki açıklama yazısını (figcaption) kullanır."""
    figure = img.find_parent("figure")
    if figure and figure.find("figcaption"):
        return _clean(figure.find("figcaption").get_text(" "))
    return _clean(img.get("title", ""))


SKIP_IMAGE_WORDS = (
    "logo", "icon", "sprite", "pixel", "avatar", "placeholder", "spacer", "blank.",
    "hit.xiti", "analytics", "tracking", "/track", "doubleclick", "facebook.com/tr",
)


def _size(value) -> float:
    """'120', '120px', '120.5' gibi değerleri sayıya çevirir; yoksa büyük kabul eder."""
    match = re.match(r"\s*(\d+(?:\.\d+)?)", str(value)) if value is not None else None
    return float(match.group(1)) if match else 999


def _extract_images(soup: BeautifulSoup, base_url: str) -> list[dict]:
    images: list[dict] = []
    seen: set[str] = set()
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
        if not src and img.get("srcset"):
            src = img["srcset"].split(",")[0].split()[0]
        if not src or src.startswith("data:"):
            continue
        src = urljoin(base_url, src)
        lower = src.lower()
        if lower.endswith(".svg") or any(k in lower for k in SKIP_IMAGE_WORDS):
            continue
        if img.get("aria-hidden") == "true":
            continue  # site bu görseli zaten süs olarak işaretlemiş
        # Küçük olduğu belirtilen görselleri (ikon, takip pikseli) atla; "1px" gibi yazımları da tanı
        if _size(img.get("width")) < 80 or _size(img.get("height")) < 80:
            continue
        if src in seen:
            continue
        seen.add(src)
        images.append({"src": src, "alt": _clean(img.get("alt", "")) or _caption(img)})
        if len(images) >= config.MAX_IMAGES:
            break
    return images
