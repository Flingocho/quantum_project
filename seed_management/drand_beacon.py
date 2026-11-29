"""Ronda pública de drand (League of Entropy) — segunda fuente de
entropía independiente para combinar con la medición cuántica.

Ver D19 en docs/DECISIONS.md y la tabla comparativa de `docs/project.md`: drand
es un randomness beacon distribuido (firmas BLS por umbral entre varios
operadores independientes) cuya seguridad depende de la dificultad del
logaritmo discreto sobre curvas elípticas — un supuesto distinto al de
este proyecto (dificultad de simular clásicamente un circuito cuántico),
y uno que un ordenador cuántico tolerante a fallos rompería (Shor). La
tesis de esta combinación no es "drand es peor, lo sustituimos" — es
"los dos supuestos no caen a la vez", así que combinar ambas fuentes
por hash es al menos tan fuerte como la mejor de las dos, y obliga a un
atacante a comprometer las dos para romper la semilla resultante.

Mismo patrón que `rcs_xeb/public_seed.py` para el hash de Bitcoin:
HTTPS a una API pública, sin caer en silencio a un valor arbitrario si
falla. Deliberadamente NO verifica la firma BLS de la ronda contra la
clave pública de drand (verificación criptográfica completa del beacon,
no solo de la conexión TLS) — mismo nivel de confianza que ya acepta
este proyecto para el hash de Bitcoin (se confía en el transporte
HTTPS, no se reverifica criptográficamente el contenido). Sería una
mejora natural, no implementada aquí.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone

import requests

_DRAND_LATEST_URL = "https://api.drand.sh/public/latest"


class DrandBeaconError(RuntimeError):
    """No se pudo obtener la ronda de drand (p.ej. sin conexión)."""


@dataclass
class DrandRound:
    round: int
    randomness_hex: str
    signature_hex: str

    @property
    def randomness_bytes(self) -> bytes:
        return bytes.fromhex(self.randomness_hex)


def fetch_latest_drand_round(timeout: float = 10.0) -> DrandRound:
    """Última ronda pública publicada por drand (League of Entropy),
    vía su API HTTP pública.
    """
    try:
        response = requests.get(_DRAND_LATEST_URL, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise DrandBeaconError(f"No se pudo consultar drand: {exc}") from exc

    try:
        data = response.json()
        round_number = int(data["round"])
        randomness_hex = str(data["randomness"])
        signature_hex = str(data["signature"])
    except (ValueError, KeyError, TypeError) as exc:
        raise DrandBeaconError(f"Respuesta de drand con formato inesperado: {response.text!r}") from exc

    if len(randomness_hex) != 64 or any(c not in "0123456789abcdef" for c in randomness_hex.lower()):
        raise DrandBeaconError(f"randomness de drand con formato inesperado: {randomness_hex!r}")

    return DrandRound(round=round_number, randomness_hex=randomness_hex, signature_hex=signature_hex)


# --- Ronda fijada por regla, no "la última" (D23 en docs/DECISIONS.md) -------
#
# Para que la ronda de drand no se pueda elegir después de ver los
# counts, se usa la primera ronda cuya hora programada es posterior al
# sello de tiempo de los counts (ver seed_management/timestamp_commit.py).
# drand programa las rondas a intervalos fijos desde su génesis, así que
# esa ronda se calcula sin consultar nada y cualquiera puede recalcularla.
#
# Parámetros de la cadena "default" de drand (League of Entropy), la misma
# que sirve `_DRAND_LATEST_URL`. Copiados de https://api.drand.sh/info el
# 2026-11-28; `tests/test_drand_beacon.py` comprueba que siguen siendo esos.
DRAND_GENESIS_TIME = 1595431050
DRAND_PERIOD_SECONDS = 30
# Margen sobre el sello: las TSA pueden truncar la hora al segundo y los
# relojes no son perfectos. La ronda elegida empieza al menos 2 s después.
DRAND_ROUND_MARGIN_SECONDS = 2

_DRAND_ROUND_URL = "https://api.drand.sh/public/{round}"


def round_time(round_number: int) -> datetime:
    """Hora programada de publicación de una ronda."""
    return datetime.fromtimestamp(
        DRAND_GENESIS_TIME + (round_number - 1) * DRAND_PERIOD_SECONDS, tz=timezone.utc
    )


def first_round_after(t: datetime, margin_seconds: float = DRAND_ROUND_MARGIN_SECONDS) -> int:
    """Primera ronda cuya hora programada es estrictamente posterior a
    `t + margin_seconds`. Es la regla de D23: determinista, recalculable
    por un auditor a partir de la hora de los sellos."""
    threshold = t.timestamp() + margin_seconds
    r = int((threshold - DRAND_GENESIS_TIME) // DRAND_PERIOD_SECONDS) + 1
    while DRAND_GENESIS_TIME + (r - 1) * DRAND_PERIOD_SECONDS <= threshold:
        r += 1
    return r


def fetch_drand_round(round_number: int, timeout: float = 10.0) -> DrandRound:
    """Una ronda concreta de drand. Lanza `DrandBeaconError` si aún no se
    ha publicado o no hay conexión."""
    try:
        response = requests.get(_DRAND_ROUND_URL.format(round=round_number), timeout=timeout)
        response.raise_for_status()
        data = response.json()
        got_round = int(data["round"])
        randomness_hex = str(data["randomness"])
        signature_hex = str(data["signature"])
    except requests.RequestException as exc:
        raise DrandBeaconError(f"No se pudo obtener la ronda {round_number} de drand: {exc}") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise DrandBeaconError(f"Respuesta de drand con formato inesperado: {exc}") from exc
    if got_round != round_number:
        raise DrandBeaconError(f"Se pidió la ronda {round_number} y drand devolvió la {got_round}.")
    if len(randomness_hex) != 64 or any(c not in "0123456789abcdef" for c in randomness_hex.lower()):
        raise DrandBeaconError(f"randomness de drand con formato inesperado: {randomness_hex!r}")
    return DrandRound(round=got_round, randomness_hex=randomness_hex, signature_hex=signature_hex)


def wait_for_drand_round(round_number: int, max_wait_seconds: float = 120.0) -> DrandRound:
    """Espera a que se publique `round_number` y la devuelve. Lanza
    `DrandBeaconError` si no aparece en `max_wait_seconds`."""
    deadline = time.monotonic() + max_wait_seconds
    wait = (round_time(round_number) - datetime.now(timezone.utc)).total_seconds()
    if wait > max_wait_seconds:
        raise DrandBeaconError(
            f"La ronda {round_number} sale dentro de {wait:.0f}s, más que el máximo ({max_wait_seconds}s)."
        )
    if wait > 0:
        time.sleep(wait)
    last_exc: DrandBeaconError | None = None
    while time.monotonic() < deadline:
        try:
            return fetch_drand_round(round_number)
        except DrandBeaconError as exc:
            last_exc = exc
            time.sleep(1.0)
    raise DrandBeaconError(f"La ronda {round_number} no apareció a tiempo: {last_exc}")
