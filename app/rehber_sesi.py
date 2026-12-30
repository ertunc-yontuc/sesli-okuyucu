"""Kullanım rehberinin cümlelerini ses dosyasına çevirir:  python -m app.rehber_sesi

Metinler static/index.html içindeki data-ses özelliklerinden alınır. Bir cümle değişirse bu komut
yeniden çalıştırılmalıdır. MP3 için bilgisayarda ffmpeg kurulu olmalıdır.
"""
import subprocess
from pathlib import Path

from bs4 import BeautifulSoup

from . import speech

STATIC = Path(__file__).resolve().parent.parent / "static"


def cumleler() -> dict[str, str]:
    sayfa = BeautifulSoup((STATIC / "index.html").read_text(encoding="utf-8"), "html.parser")
    return {e["data-id"]: e["data-ses"] for e in sayfa.select("#rehber [data-ses]")}


def main() -> None:
    hedef = STATIC / "rehber"
    hedef.mkdir(exist_ok=True)
    for ad, metin in cumleler().items():
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", "pipe:0", "-b:a", "48k", str(hedef / f"{ad}.mp3")],
            input=speech.piper_text_to_speech(metin), check=True,
        )
        print(ad)


if __name__ == "__main__":
    main()
