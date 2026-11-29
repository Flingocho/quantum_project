"""Semilla pública para decidir qué circuito RCS se ejecuta.

Ver D11 en docs/DECISIONS.md y la nota "Segundo hallazgo" en
docs/modules/rcs_xeb.md: qué circuito se ejecuta debe decidirse a partir de
una fuente pública que nadie pueda manipular ni predecir de antemano —
no de un valor elegido a mano por el equipo. Se usa el hash del último
bloque de Bitcoin, siguiendo el mismo patrón que el protocolo VRS citado
en docs/ARCHITECTURE.md (Quantinuum/JPMorganChase): el coste del
proof-of-work hace que nadie pueda elegir ese hash a su conveniencia, y
es trivialmente verificable por cualquiera consultando cualquier
explorador de bloques público.

Esto decide *qué circuito se ejecuta*, no la semilla validada por XEB
final (esa sigue siendo el resultado de ejecutar el circuito y
verificarlo con XEB — ver Bloque 2 en docs/ARCHITECTURE.md).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import requests

_BLOCKSTREAM_HASH_URL = "https://blockstream.info/api/blocks/tip/hash"
_BLOCKSTREAM_HEIGHT_URL = "https://blockstream.info/api/blocks/tip/height"


class PublicSeedError(RuntimeError):
    """No se pudo obtener la semilla pública (p.ej. sin conexión)."""


@dataclass
class PublicSeed:
    block_height: int
    block_hash: str
    seed: int
    source: str


def fetch_latest_bitcoin_block(timeout: float = 10.0) -> tuple[int, str]:
    """Devuelve (altura, hash) del último bloque de Bitcoin minado, vía
    la API pública de Blockstream.
    """
    try:
        hash_response = requests.get(_BLOCKSTREAM_HASH_URL, timeout=timeout)
        hash_response.raise_for_status()
        height_response = requests.get(_BLOCKSTREAM_HEIGHT_URL, timeout=timeout)
        height_response.raise_for_status()
    except requests.RequestException as exc:
        raise PublicSeedError(f"No se pudo consultar Blockstream: {exc}") from exc

    block_hash = hash_response.text.strip()
    if len(block_hash) != 64 or any(c not in "0123456789abcdef" for c in block_hash):
        raise PublicSeedError(f"Hash de bloque con formato inesperado: {block_hash!r}")

    try:
        block_height = int(height_response.text.strip())
    except ValueError as exc:
        raise PublicSeedError(
            f"Altura de bloque con formato inesperado: {height_response.text!r}"
        ) from exc

    return block_height, block_hash


def derive_seed_from_hash(block_hash: str) -> int:
    """Deriva un entero de 32 bits, determinista y reproducible por
    cualquiera, a partir del hash de un bloque.

    Se aplica SHA-256 sobre el hash en vez de truncarlo directamente,
    para no depender de si alguna sub-parte concreta del hash de Bitcoin
    tiene algún sesgo conocido relacionado con la minería.
    """
    digest = hashlib.sha256(block_hash.encode("ascii")).digest()
    return int.from_bytes(digest[:4], byteorder="big")


def get_public_seed(timeout: float = 10.0) -> PublicSeed:
    """Obtiene la semilla pública actual: último bloque de Bitcoin minado
    + la seed entera derivada de su hash.

    Lanza `PublicSeedError` si no hay conexión — nunca cae a un valor
    arbitrario en silencio, porque eso rompería la propiedad de
    auditabilidad que es el motivo de usar esta fuente.
    """
    height, block_hash = fetch_latest_bitcoin_block(timeout=timeout)
    seed = derive_seed_from_hash(block_hash)
    return PublicSeed(block_height=height, block_hash=block_hash, seed=seed, source="bitcoin")
