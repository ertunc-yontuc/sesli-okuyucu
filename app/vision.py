"""Google Cloud Vision ile görseldeki nesneleri, etiketleri ve yazıları bulur."""
import base64

import requests

from . import config
from .scraper import fetch

VISION_URL = "https://vision.googleapis.com/v1/images:annotate"
MAX_IMAGE_BYTES = 4 * 1024 * 1024


def analyze_image(image_url: str) -> dict:
    """Görseli indirip Vision API'ye gönderir. Etiket, nesne ve metin döndürür."""
    if not config.GOOGLE_VISION_API_KEY:
        return {"labels": [], "objects": [], "text": ""}

    content = fetch(image_url, max_bytes=MAX_IMAGE_BYTES).content
    body = {
        "requests": [
            {
                "image": {"content": base64.b64encode(content).decode("ascii")},
                "features": [
                    {"type": "LABEL_DETECTION", "maxResults": 10},
                    {"type": "OBJECT_LOCALIZATION", "maxResults": 10},
                    {"type": "TEXT_DETECTION", "maxResults": 1},
                ],
            }
        ]
    }
    resp = requests.post(
        VISION_URL,
        params={"key": config.GOOGLE_VISION_API_KEY},
        json=body,
        timeout=config.REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    result = resp.json()["responses"][0]
    if "error" in result:
        raise RuntimeError(result["error"].get("message", "Vision hatası"))

    labels = [
        f'{l["description"]} (%{round(l["score"] * 100)})'
        for l in result.get("labelAnnotations", [])
        if l.get("score", 0) >= 0.6
    ]
    objects = sorted({o["name"] for o in result.get("localizedObjectAnnotations", []) if o.get("score", 0) >= 0.5})
    texts = result.get("textAnnotations", [])
    text = texts[0]["description"].strip()[:300] if texts else ""
    return {"labels": labels, "objects": objects, "text": text}
