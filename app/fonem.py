"""Metni ses birimlerine (fonem numaralarına) çevirir.

Ücretsiz sunucu sesi kendisi üretemeyecek kadar yavaştır. Bu yüzden iş ikiye bölünür: sunucu
yalnızca hafif olan bu adımı yapar, sesi ziyaretçinin tarayıcısı üretir (static/ses/isci.js).
"""
import importlib.util
import json
import threading
from pathlib import Path

_ayar = json.loads((Path(__file__).with_name("ses_ayar.json")).read_text(encoding="utf-8"))
_kilit = threading.Lock()
_cevirici = None


def var_mi() -> bool:
    return importlib.util.find_spec("piper_tts") is not None


def cevir(metin: str) -> list[list[int]]:
    """Her cümle için modelin beklediği numara listesini döndürür."""
    global _cevirici
    from piper_tts.phoneme_ids import phonemes_to_ids
    from piper_tts.phonemize_espeak import EspeakPhonemizer

    with _kilit:  # çevirici aynı anda tek metin işler
        if _cevirici is None:
            _cevirici = EspeakPhonemizer()
        cumleler = _cevirici.phonemize(_ayar["espeak"]["voice"], metin, vowel_clusters=_ayar["vowel_clusters"])
    return [phonemes_to_ids(c, _ayar["phoneme_id_map"]) for c in cumleler if c]
