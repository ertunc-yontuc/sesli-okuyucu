"""PDF belgelerinden metin çıkarır (pypdf)."""
import io
import re
import time

from .scraper import ScrapeError

EN_COK_SAYFA = 300
EN_COK_SURE = 25  # saniye


def _duzenle(ham: str) -> str:
    """PDF'te her satır ayrı gelir; satırları cümlelere ve paragraflara birleştirir."""
    ham = re.sub(r"(\w)[-\u00ad]\n(\w)", r"\1\2", ham)  # satır sonunda bölünmüş kelime
    satirlar = [re.sub(r"\s+", " ", s).strip() for s in ham.split("\n")]
    sonuc = ""
    for satir in satirlar:
        if not satir or satir.isdigit():  # boş satır ya da sayfa numarası
            continue
        sonuc += satir + ("\n" if re.search(r"[.!?:]$", satir) else " ")
    return sonuc.strip()


def pdf_oku(veri: bytes, ad: str = "") -> dict:
    """{"title", "text", "pages"} döndürür."""
    from pypdf import PdfReader

    if not veri[:1024].lstrip().startswith(b"%PDF"):
        raise ScrapeError("Bu dosya bir PDF değil.")
    bitis = time.monotonic() + EN_COK_SURE
    try:
        okuyucu = PdfReader(io.BytesIO(veri))
        if okuyucu.is_encrypted and not okuyucu.decrypt(""):
            raise ScrapeError("Bu PDF parolayla korunuyor, okunamadı.")
        sayfa_sayisi = len(okuyucu.pages)
        parcalar = []
        for sayfa in okuyucu.pages[:EN_COK_SAYFA]:
            parcalar.append(_duzenle(sayfa.extract_text() or ""))
            if time.monotonic() > bitis:
                break
        baslik = str((okuyucu.metadata and okuyucu.metadata.title) or "").strip()
    except ScrapeError:
        raise
    except Exception as exc:
        raise ScrapeError("PDF açılamadı. Dosya bozuk olabilir.") from exc
    metin = "\n".join(p for p in parcalar if p)
    if len(metin) < 50:
        raise ScrapeError("PDF'te okunabilir metin bulunamadı. Belge taranmış resimlerden oluşuyor olabilir.")
    ad = re.sub(r"\.pdf$", "", ad.strip(), flags=re.I)[:150]
    if not re.search(r"[^\W\d_]{3}", ad):  # "1706.03762" gibi adlar bir şey anlatmaz
        ad = baslik[:150] or ad
    return {"title": ad or "PDF belgesi", "text": metin, "pages": sayfa_sayisi}
