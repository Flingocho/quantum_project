"""Ronda pública de drand (League of Entropy) — segunda fuente de
entropía independiente para combinar con la medición cuántica.

Ver D19 en DECISIONS.md y la tabla comparativa de `../project.md`: drand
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

from dataclasses import dataclass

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
