"""Kullanım sınırı: art arda gelen istekler ücretsiz yapay zekâ kotasını bitirmesin."""
import threading
import time
from collections import deque

PENCERE = 60.0  # saniye


class Sinir:
    """Kayan pencere: her anahtar için son bir dakikadaki istekleri sayar."""

    def __init__(self) -> None:
        self._kayit: dict[str, deque[float]] = {}
        self._kilit = threading.Lock()

    def izin(self, anahtar: str, en_cok: int, simdi: float | None = None) -> int:
        """İzin varsa 0, yoksa kaç saniye beklemek gerektiğini döndürür."""
        simdi = time.monotonic() if simdi is None else simdi
        with self._kilit:
            if len(self._kayit) > 5000:  # eski ziyaretçiler belleği doldurmasın
                self._kayit = {k: d for k, d in self._kayit.items() if d and simdi - d[-1] < PENCERE}
            zamanlar = self._kayit.setdefault(anahtar, deque())
            while zamanlar and simdi - zamanlar[0] >= PENCERE:
                zamanlar.popleft()
            if len(zamanlar) >= en_cok:
                return int(PENCERE - (simdi - zamanlar[0])) + 1
            zamanlar.append(simdi)
            return 0


sinir = Sinir()
