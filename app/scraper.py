"""Beautiful Soup ile sayfadaki metni ve görselleri çıkarır."""
import ipaddress
import re
import socket
import time
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from bs4.element import PreformattedString

from . import config, tarayici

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


BLOCK_TAGS = [*TEXT_TAGS, "h5", "h6", "div", "section", "article", "main", "dd", "dt", "pre", "a"]
MENU_WORDS = re.compile(r"\b(menu|nav|navbar|navigation|footer|breadcrumbs?|cookies?|dropdown|sidebar)\b", re.I)
MIN_TEXT = 200  # bundan kısa metin, içeriğin bulunamadığını gösterir
REFERENCE_PARTS = "ol.references, .reflist, sup.reference, .mw-editsection"  # Vikipedi kaynakçası
MAX_REDIRECTS = 6


class ScrapeError(Exception):
    pass


def normalize_url(url: str) -> str:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url


def _genel_ip(adres: str) -> bool:
    """Adres internete açık bir IP mi? (yerel, özel ve ayrılmış aralıklar değildir)"""
    ip = ipaddress.ip_address(adres.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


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
        if not _genel_ip(info[4][0]):
            raise ScrapeError("Yerel ağ adresleri taranamaz.")


def _check_peer(resp: requests.Response, url: str) -> None:
    """Gerçekten bağlanılan IP'yi de denetler: alan adı denetimden sonra yerel adrese çevrilmiş olabilir."""
    if requests.utils.get_environ_proxies(url):
        return  # vekil sunucu varsa bağlanılan adres sitenin değil, vekilindir
    sock = getattr(getattr(resp.raw, "connection", None), "sock", None)
    if sock is not None and not _genel_ip(sock.getpeername()[0]):
        resp.close()
        raise ScrapeError("Yerel ağ adresleri taranamaz.")


def fetch(url: str, max_bytes: int = config.MAX_DOWNLOAD_BYTES) -> requests.Response:
    """Adresi indirir. Her yönlendirme adımı ayrıca denetlenir; boyut ve süre sınırlıdır."""
    with requests.Session() as session:
        for _ in range(MAX_REDIRECTS + 1):
            _ensure_public(url)
            resp = session.get(
                url, headers=HEADERS, timeout=config.REQUEST_TIMEOUT, stream=True, allow_redirects=False
            )
            _check_peer(resp, url)
            target = session.get_redirect_target(resp)
            if not target:
                break
            resp.close()
            url = urljoin(url, target)
        else:
            raise ScrapeError("Site çok fazla yönlendirme yapıyor.")

        with resp:
            resp.raise_for_status()
            deadline = time.monotonic() + 2 * config.REQUEST_TIMEOUT
            content = bytearray()
            for chunk in resp.iter_content(64 * 1024):
                content += chunk
                if len(content) > max_bytes:
                    raise ScrapeError("Dosya çok büyük.")
                if time.monotonic() > deadline:
                    raise ScrapeError("Site çok yavaş yanıt veriyor. Daha sonra tekrar deneyin.")
            resp._content = bytes(content)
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


def _request_error(exc: requests.RequestException) -> str:
    code = getattr(getattr(exc, "response", None), "status_code", None)
    if code == 404:
        return "Sayfa bulunamadı. Adresi kontrol edin."
    if code in (401, 403, 429):
        return "Site bu sayfanın otomatik okunmasına izin vermiyor."
    if isinstance(exc, requests.Timeout):
        return "Site zamanında yanıt vermedi. Tekrar deneyin."
    if isinstance(exc, requests.exceptions.SSLError):
        return "Sitenin güvenlik sertifikası doğrulanamadı."
    return "Sayfa açılamadı. Adresi kontrol edip tekrar deneyin."


def scrape(url: str) -> dict:
    """Sayfayı ya da PDF'i indirir; başlık, düz metin ve görsel listesini döndürür."""
    try:
        resp = fetch(url)
    except ScrapeError:
        raise
    except requests.RequestException as exc:
        raise ScrapeError(_request_error(exc)) from exc

    content_type = resp.headers.get("Content-Type", "html").lower()
    if "application/pdf" in content_type or resp.content[:5] == b"%PDF-":
        from .pdf import pdf_oku

        belge = pdf_oku(resp.content, unquote(urlparse(resp.url).path.rsplit("/", 1)[-1]))
        return {"url": resp.url, "title": belge["title"], "images": [], "kind": "pdf",
                "text": belge["text"][: config.MAX_PAGE_CHARS]}
    if "html" not in content_type:
        raise ScrapeError("Bu adres bir web sayfası değil.")

    # Boş görünen site içeriğini JavaScript ile yüklüyor olabilir: gerçek bir tarayıcıyla bir kez daha dene
    page = _parse(_decode(resp), resp.url)
    if len(page["text"]) < MIN_TEXT:
        rendered = tarayici.html_al(resp.url, _ensure_public)
        if rendered:
            second = _parse(*rendered)
            if len(second["text"]) > len(page["text"]):
                page = second

    if len(page["text"]) < 50:
        raise ScrapeError(
            "Sayfada okunabilir metin bulunamadı. Site içeriğini sonradan yüklüyor ya da resim olarak gösteriyor olabilir."
        )
    return page


def _decode(resp: requests.Response) -> str:
    resp.encoding = resp.apparent_encoding or resp.encoding
    return resp.text


def _parse(html: str, url: str) -> dict:
    """HTML'den başlığı, ana metni ve görselleri ayıklar."""
    soup = BeautifulSoup(html, "html.parser")
    title = (_clean(soup.title.get_text()) if soup.title else "") or urlparse(url).hostname

    # Görselleri gürültü temizliğinden önce topla (figure/aside içindekiler de olabilir)
    images = _extract_images(soup, url)

    for tag in soup(NOISE_TAGS) + soup.select(REFERENCE_PARTS):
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
    text = "\n".join(parts)
    if len(text) < MIN_TEXT:  # site paragraf etiketi kullanmıyor: metin div, span ve bağlantılarda
        text = max(text, _block_text(soup), key=len)

    return {
        "url": url,
        "title": title,
        "text": text[: config.MAX_PAGE_CHARS],
        "images": images,
    }


def _block_text(soup: BeautifulSoup) -> str:
    """Paragraf etiketi kullanmayan sitelerde metni bulunduğu kutuya göre toplar.

    Önce bağlantı olmayan metinler denenir; yetmezse (ör. haber başlıkları) bağlantılar da alınır.
    """
    blocks: dict[int, tuple[object, list[str]]] = {}
    for node in (soup.body or soup).find_all(string=True):
        if isinstance(node, PreformattedString) or not node.strip():
            continue  # yorum satırları ve boşluklar
        box = node.find_parent(BLOCK_TAGS)
        if box is None or any(MENU_WORDS.search(" ".join([*p.get("class", []), p.get("id") or ""]))
                              for p in [box, *box.parents] if p.name not in ("body", "html", "[document]")):
            continue
        blocks.setdefault(id(box), (box, []))[1].append(str(node))
    items = [(box, _tidy(_clean(" ".join(texts)))) for box, texts in blocks.values()]
    items = [(box, text) for box, text in items if len(text) >= 25]
    plain = [text for box, text in items if not (box.name == "a" or box.find_parent("a") or _link_density(box, text) > 0.6)]
    chosen = plain if sum(map(len, plain)) >= 5 * MIN_TEXT else [text for _, text in items]
    return "\n".join(dict.fromkeys(chosen))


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
