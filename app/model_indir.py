"""Türkçe Piper ses modelini resmî Hugging Face deposundan "sesler" klasörüne indirir.

Sunucuda kurulum sırasında bir kez çalışır:  python -m app.model_indir
Dosyalar zaten varsa bir şey yapmaz.
"""
import sys
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/"
FILES = {
    "tr_TR-dfki-medium.onnx": 63221984,  # beklenen boyut (bayt)
    "tr_TR-dfki-medium.onnx.json": 6240,
}
TARGET = Path(__file__).resolve().parent.parent / "sesler"


def main() -> int:
    TARGET.mkdir(exist_ok=True)
    for name, size in FILES.items():
        path = TARGET / name
        if path.is_file() and path.stat().st_size == size:
            print(f"{name} zaten var.")
            continue
        print(f"{name} indiriliyor…", flush=True)
        tmp = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(BASE + name, tmp)
        if tmp.stat().st_size != size:
            tmp.unlink()
            print(f"{name} eksik indi, kurulum durduruldu.", file=sys.stderr)
            return 1
        tmp.replace(path)
    print("Ses modeli hazır.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
