"""HMAC-DRBG (NIST SP 800-90A) sembrado con una semilla validada por XEB.

Expande unos cientos de bits de entropía validada (cara, escasa) en
el volumen de ruido que necesitan los módulos de IA (Bloque 3), sin
volver a tocar el circuito cuántico por cada bit — ver Bloque 2 en
docs/ARCHITECTURE.md.
"""

from __future__ import annotations

import hmac
from hashlib import sha256


class HmacDrbg:
    """Implementación mínima de HMAC_DRBG con SHA-256, siguiendo NIST SP
    800-90A (sección 10.1.2). No implementa el `additional_input` opcional
    de `Generate` ni el chequeo de `reseed_interval` (2^48 llamadas) del
    estándar completo — irrelevantes en el volumen de uso de este proyecto.
    """

    _HASH_LEN = sha256().digest_size  # 32 bytes

    def __init__(self, entropy: bytes, personalization: bytes = b""):
        if len(entropy) < 32:
            raise ValueError(
                f"Se requieren al menos 32 bytes (256 bits) de entropía, "
                f"se dieron {len(entropy)}."
            )
        self._key = b"\x00" * self._HASH_LEN
        self._value = b"\x01" * self._HASH_LEN
        self._reseed_counter = 1
        self._update(entropy + personalization)

    def _hmac(self, key: bytes, data: bytes) -> bytes:
        return hmac.new(key, data, sha256).digest()

    def _update(self, seed_material: bytes | None) -> None:
        self._key = self._hmac(self._key, self._value + b"\x00" + (seed_material or b""))
        self._value = self._hmac(self._key, self._value)
        if seed_material is not None:
            self._key = self._hmac(self._key, self._value + b"\x01" + seed_material)
            self._value = self._hmac(self._key, self._value)

    def reseed(self, entropy: bytes) -> None:
        if len(entropy) < 32:
            raise ValueError("Se requieren al menos 32 bytes (256 bits) de entropía para reseed.")
        self._update(entropy)
        self._reseed_counter = 1

    def generate(self, num_bytes: int) -> bytes:
        """Devuelve `num_bytes` de bits pseudoaleatorios. Cada llamada
        avanza el estado interno (no se repite nunca la misma salida).
        """
        output = b""
        while len(output) < num_bytes:
            self._value = self._hmac(self._key, self._value)
            output += self._value
        self._update(None)
        self._reseed_counter += 1
        return output[:num_bytes]

    @property
    def reseed_counter(self) -> int:
        return self._reseed_counter
