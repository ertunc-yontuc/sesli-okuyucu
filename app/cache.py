"""Redis önbelleği. Redis çalışmıyorsa aynı süreli bellek içi önbelleğe düşer."""
import hashlib
import json
import logging
import threading
import time

from . import config

log = logging.getLogger(__name__)
MAX_MEMORY_ITEMS = 200  # bellek içi önbellekte en çok bu kadar sonuç tutulur


class Cache:
    def __init__(self) -> None:
        self._redis = None
        self._memory: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()
        try:
            import redis

            client = redis.from_url(config.REDIS_URL, socket_connect_timeout=2)
            client.ping()
            self._redis = client
            log.info("Redis bağlantısı kuruldu: %s", config.REDIS_URL)
        except Exception as exc:  # Redis kurulu değil ya da kapalı
            log.warning("Redis kullanılamıyor (%s); bellek içi önbellek kullanılacak.", exc)

    @property
    def backend(self) -> str:
        return "redis" if self._redis else "bellek"

    @staticmethod
    def key_for(url: str) -> str:
        return "sayfa:" + hashlib.sha256(url.strip().encode("utf-8")).hexdigest()

    def get(self, url: str) -> dict | None:
        key = self.key_for(url)
        if self._redis:
            raw = self._redis.get(key)
            return json.loads(raw) if raw else None
        with self._lock:
            item = self._memory.get(key)
            if not item:
                return None
            expires_at, raw = item
            if time.time() > expires_at:
                self._memory.pop(key, None)
                return None
        return json.loads(raw)

    def set(self, url: str, value: dict, ttl: int = config.CACHE_TTL_SECONDS) -> None:
        key = self.key_for(url)
        raw = json.dumps(value, ensure_ascii=False)
        if self._redis:
            self._redis.setex(key, ttl, raw)
        else:
            with self._lock:
                self._memory.pop(key, None)
                self._memory[key] = (time.time() + ttl, raw)
                while len(self._memory) > MAX_MEMORY_ITEMS:  # en eskisi çıkar
                    self._memory.pop(next(iter(self._memory)))


cache = Cache()
