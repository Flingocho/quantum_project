"""Política de reseed en producción (ver "Notas de implementación
pendientes" en docs/modules/drbg_seeds.md): un `HmacDrbg` de larga vida no
debería respaldarse indefinidamente en una sola semilla validada por XEB —
por barato que sea generar bytes pseudoaleatorios una vez sembrado, cada
byte generado es salida derivada de la misma semilla de 512 bits.

Por qué por bytes generados y no por tiempo: el patrón de uso real de
este DRBG (ver `ui/app.py`) es a demanda y a ráfagas — una predicción de
smoothing o una certificación de radio piden mucho ruido de golpe, luego
puede pasar un buen rato sin actividad. Un límite de tiempo no dice nada
del volumen real de salida bajo ese patrón; un límite de bytes generados
sí mide directamente cuánta exposición ha tenido la semilla activa.

Deliberadamente independiente de `dp_smoothing` (mismo criterio que el
resto de `seed_management`, ver drbg_seeds.md): el umbral por defecto es
un valor razonable elegido a mano, ajustable por despliegue con
`reseed_after_bytes` — no se deriva del tamaño de imagen de ningún
modelo concreto.
"""

from __future__ import annotations

from .drbg import HmacDrbg
from .store import SeedStore

DEFAULT_RESEED_AFTER_BYTES = 10_000_000  # 10 MB


class SeedStoreExhaustedError(RuntimeError):
    """No queda ninguna semilla validada por XEB sin consumir en la reserva
    cuando toca reseedar — hay que validar más semillas (Bloque 1)
    antes de seguir generando ruido."""


class ManagedDrbg:
    """Envuelve un `HmacDrbg` ya sembrado + una `SeedStore`, y reseedea
    automáticamente con una nueva semilla validada por XEB de la reserva cada
    vez que se superan `reseed_after_bytes` bytes generados desde la
    última (re)siembra.

    El chequeo es perezoso: se evalúa al principio de `generate()`, así
    que el reseed real ocurre en la primera llamada *después* de cruzar
    el umbral, no a mitad de la llamada que lo cruza — evita cortar una
    petición de ruido en dos semillas distintas a mitad de camino.

    La siembra inicial la sigue haciendo el llamador (igual que hoy en
    `ui/app.py`: `store.consume(seed_id)` -> `HmacDrbg(entropy=bits)`),
    para no romper ese patrón ya existente — `ManagedDrbg` solo añade la
    política de reseed automático encima.
    """

    def __init__(
        self,
        drbg: HmacDrbg,
        store: SeedStore,
        reseed_after_bytes: int = DEFAULT_RESEED_AFTER_BYTES,
        initial_seed_id: str | None = None,
    ):
        if reseed_after_bytes <= 0:
            raise ValueError("reseed_after_bytes debe ser positivo.")
        self._drbg = drbg
        self._store = store
        self._reseed_after_bytes = reseed_after_bytes
        self._bytes_since_seed = 0
        self._reseed_count = 0
        self._current_seed_id = initial_seed_id

    @property
    def bytes_since_seed(self) -> int:
        return self._bytes_since_seed

    @property
    def reseed_count(self) -> int:
        """Cuántas veces se ha reseedado automáticamente desde que se
        creó este `ManagedDrbg` — no cuenta la siembra inicial, que la
        hizo el llamador antes de construirlo."""
        return self._reseed_count

    @property
    def current_seed_id(self) -> str | None:
        """`id` de la semilla validada por XEB que respalda la salida actual
        (`None` si no se pasó `initial_seed_id` y todavía no ha habido
        ningún reseed automático)."""
        return self._current_seed_id

    def generate(self, num_bytes: int) -> bytes:
        if self._bytes_since_seed >= self._reseed_after_bytes:
            self._reseed_from_store()
        output = self._drbg.generate(num_bytes)
        self._bytes_since_seed += num_bytes
        return output

    def _reseed_from_store(self) -> None:
        seed_id = self._next_unconsumed_seed_id()
        bits = self._store.consume(seed_id)
        self._drbg.reseed(bits)
        self._current_seed_id = seed_id
        self._bytes_since_seed = 0
        self._reseed_count += 1

    def _next_unconsumed_seed_id(self) -> str:
        """La semilla sin consumir más antigua de la reserva (orden
        FIFO por `created_at`) — agota primero las semillas validadas por XEB
        más veteranas en vez de un orden arbitrario."""
        available = [meta for meta in self._store.list_metadata() if not meta["consumed"]]
        if not available:
            raise SeedStoreExhaustedError(
                "No quedan semillas validadas por XEB sin consumir en la reserva "
                "para reseedar — hay que validar más semillas (Bloque 1) "
                "antes de seguir generando ruido."
            )
        oldest = min(available, key=lambda meta: meta["created_at"])
        return oldest["id"]
