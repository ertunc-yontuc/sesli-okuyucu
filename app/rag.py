"""Uzun sayfalarda soruya en yakın bölümleri bulur (RAG'ın "getirme" adımı).

Metin başlıklarıyla birlikte küçük parçalara bölünür ve her parça BM25 yöntemiyle
puanlanır. Hesap sunucuda yapılır; dış servise istek gitmez, kota harcanmaz.
"""
import math
import re
from collections import Counter
from functools import lru_cache

PARCA_BOYU = 900      # bir parçanın yaklaşık karakter sayısı
BAGLAM_BOYU = 12000   # modele gönderilecek en uzun metin
GIRIS_BOYU = 1500     # sayfanın başı her zaman eklenir (genel sorular için)
K1, B = 1.2, 0.75     # BM25'in yaygın kullanılan ayarları

DOLGU = set(
    "acaba ama ancak bana bazı belki ben bir biraz biri bu bunu bunun da daha de değil diye en gibi hangi "
    "hangisi hani hem hep her hiç için ile ise kaç kadar ki kim kimdir mi mı mu mü nasıl ne neden nedir neler "
    "nerede neresi niçin o olan olarak oldu olduğu olmuştur onu onun peki sayfa sayfada söyle şu ve veya var "
    "vardır ya yani yok the of and to in is are was were what when who where which how a an on for by with".split()
)


def _kucult(metin: str) -> str:
    metin = metin.replace("I", "ı").replace("İ", "i").lower()
    return metin.translate(str.maketrans("âîû", "aiu"))


def kokler(metin: str) -> list[str]:
    """Kelimeleri ilk 5 harflerine indirir: 'depremlerin', 'depremde' -> 'depre'.

    Türkçe sondan eklemeli olduğu için bu basit yöntem ekleri büyük ölçüde temizler.
    """
    return [k[:5] for k in re.findall(r"\w+", _kucult(metin)) if k not in DOLGU and (len(k) > 1 or k.isdigit())]


def turkce_mi(metin: str) -> bool:
    """Metin Türkçe mi? Çok kullanılan Türkçe ve yabancı kelimelerin sayısına bakar."""
    kelimeler = Counter(re.findall(r"\w+", _kucult(metin[:20000])))
    turkce = sum(kelimeler[k] for k in ("ve", "bir", "bu", "için", "ile", "olarak", "da", "de"))
    yabanci = sum(kelimeler[k] for k in ("the", "of", "and", "und", "der", "die", "la", "el", "les", "que"))
    return turkce >= yabanci


def _baslik_mi(satir: str) -> bool:
    return len(satir) < 90 and not re.search(r"[.!?:;,]$", satir)


def parcala(metin: str) -> list[str]:
    """Metni en fazla PARCA_BOYU civarında parçalara böler; her parçaya bölüm başlığını ekler."""
    parcalar: list[str] = []
    baslik, tampon = "", ""

    def bitir() -> None:
        nonlocal tampon
        if tampon.strip():
            parcalar.append(f"{baslik}\n{tampon.strip()}" if baslik else tampon.strip())
        tampon = ""

    for satir in metin.split("\n"):
        satir = satir.strip()
        if not satir:
            continue
        if _baslik_mi(satir):
            if len(tampon) > PARCA_BOYU / 3:
                bitir()
            if tampon:
                tampon += " " + satir  # kısa liste öğeleri tek parçada kalsın
            else:
                baslik = satir
            continue
        for cumle in re.split(r"(?<=[.!?])\s+", satir):
            while len(cumle) > PARCA_BOYU:  # noktasız çok uzun metin
                bitir()
                parcalar.append(cumle[:PARCA_BOYU])
                cumle = cumle[PARCA_BOYU:]
            if len(tampon) + len(cumle) > PARCA_BOYU:
                bitir()
            tampon += (" " if tampon else "") + cumle
    bitir()
    return parcalar


@lru_cache(maxsize=32)
def _dizin(metin: str) -> tuple[list[str], list[Counter], Counter, float]:
    """Parçaları ve kelime sayılarını hazırlar; aynı sayfaya gelen sonraki sorularda yeniden hesaplanmaz."""
    parcalar = parcala(metin)
    sayimlar = [Counter(kokler(p)) for p in parcalar]
    gecen = Counter(k for s in sayimlar for k in s)
    ortalama = sum(sum(s.values()) for s in sayimlar) / max(len(sayimlar), 1)
    return parcalar, sayimlar, gecen, ortalama or 1.0


def puanla(soru: str, metin: str, onceki_soru: str = "") -> list[tuple[float, int]]:
    """(puan, parça sırası) listesini en yüksekten başlayarak döndürür; puanı 0 olanlar yoktur."""
    parcalar, sayimlar, gecen, ortalama = _dizin(metin)
    agirlik: dict[str, float] = {k: 0.4 for k in kokler(onceki_soru)}  # "peki ondan önce?" gibi sorular için
    agirlik.update({k: 1.0 for k in kokler(soru)})
    sonuc = []
    for i, sayim in enumerate(sayimlar):
        uzunluk = sum(sayim.values())
        puan = 0.0
        for kok, w in agirlik.items():
            tf = sayim.get(kok, 0)
            if tf:
                idf = math.log(1 + (len(parcalar) - gecen[kok] + 0.5) / (gecen[kok] + 0.5))
                puan += w * idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * uzunluk / ortalama))
        if puan > 0:
            sonuc.append((puan, i))
    return sorted(sonuc, key=lambda x: (-x[0], x[1]))


def ilgili_metin(soru: str, metin: str, onceki_soru: str = "", sinir: int = 15000) -> str:
    """Kısa sayfada metnin tamamını, uzun sayfada giriş ile soruya en yakın parçaları döndürür."""
    if len(metin) <= sinir:
        return metin
    puanlar = puanla(soru, metin, onceki_soru)
    if not puanlar:
        return metin[:sinir]  # genel soru ("en önemli bilgiler neler?"): sayfanın başı
    parcalar = _dizin(metin)[0]
    secilen, toplam = set(), 0
    for _, i in puanlar:
        if toplam + len(parcalar[i]) > BAGLAM_BOYU:
            break
        secilen.add(i)
        toplam += len(parcalar[i])
    bolumler = "\n[...]\n".join(parcalar[i] for i in sorted(secilen))
    return f"{metin[:GIRIS_BOYU]}\n[...]\n{bolumler}"
