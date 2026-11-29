"""Compromiso de los counts con sello de tiempo RFC 3161, antes de conocer
la ronda de drand con la que se combinan (D23 en docs/DECISIONS.md).

El problema que resuelve (D20): a 8-12 qubits el operador puede fabricar
counts con un XEB válido sin tocar hardware cuántico. Si pudiera ver la
ronda de drand antes de fijar los counts, podría probar muchos counts
falsos hasta que la semilla combinada le conviniera. Con este módulo:

1. Los counts (más los datos del job y una sal aleatoria) se serializan
   de forma canónica y se resumen con SHA-256: el compromiso.
2. Ese hash se sella en DOS autoridades de sellado de tiempo
   independientes (TSA, RFC 3161). Cada una devuelve un token firmado
   con la hora a la que vio el hash.
3. La ronda de drand que se usa NO es "la última", sino la primera cuya
   hora programada es posterior al sello más tardío (+ margen). Ver
   `seed_management/drand_beacon.py::first_round_after`.

Así, aunque los counts fueran falsos, el operador ya no puede elegir la
semilla: los fijó sin saber qué ronda de drand iba a salir.

Lo que NO resuelve, y hay que decirlo así:
- Hay que confiar en las TSA (por eso son dos, independientes: tendrían
  que coludir las dos para antedatar un sello).
- Quien selle en secreto k conjuntos de counts distintos puede, al ver
  drand, quedarse con el que más le convenga: gana hasta log2(k) bits de
  sesgo, no el control de la semilla.
- La parte cuántica sigue siendo falsificable a esta escala. Lo que
  cambia es que falsificarla ya no da el control de la semilla.

La sal hace que el compromiso no revele nada de los counts mientras la
semilla está sin usar. Los counts y la sal se guardan solo en la reserva
cifrada y se revelan para auditar una semilla ya consumida (commit-reveal).

Usa la herramienta `openssl ts` del sistema para construir las
peticiones y verificar los tokens: ni `cryptography` ni la librería
estándar implementan RFC 3161, y `openssl` ya viene en Linux y macOS.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests

# Dos TSA de operadores independientes. FreeTSA (Alemania, gratuita) y
# DigiCert (EE. UU., CA comercial). Fijadas aquí, no configurables en
# caliente, para que la lista también esté decidida de antemano.
TSA_URLS: dict[str, str] = {
    "freetsa": "https://freetsa.org/tsr",
    "digicert": "http://timestamp.digicert.com",
}

_CERTS_DIR = Path(__file__).resolve().parent / "tsa_certs"
# Cada TSA se verifica SOLO contra su propia raíz, fijada en el repo. Así
# la etiqueta de un sello queda ligada a quien lo firmó: un sello de FreeTSA
# copiado y etiquetado como "digicert" no verifica (ver D25).
# - FreeTSA: https://freetsa.org/files/cacert.pem
#   (SHA-256 A6:37:9E:7C:...:1D:18:AA:BC).
# - DigiCert: "DigiCert Trusted Root G4", extraída del bundle de certifi;
#   es la raíz de la cadena con la que firma timestamp.digicert.com.
TSA_ROOTS: dict[str, Path] = {
    "freetsa": _CERTS_DIR / "freetsa_cacert.pem",
    "digicert": _CERTS_DIR / "digicert_trusted_root_g4.pem",
}

COMMITMENT_VERSION = "D23-v1"


class TimestampError(RuntimeError):
    """No se pudo obtener o verificar un sello de tiempo."""


@dataclass
class TsaToken:
    tsa_name: str
    url: str
    gen_time: str  # ISO-8601 UTC, la hora que firma la TSA
    token_b64: str  # respuesta RFC 3161 completa (DER), en base64

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> TsaToken:
        return cls(**d)


def new_salt() -> str:
    return secrets.token_hex(32)


def commitment_payload(
    counts: dict[str, int],
    job_id: str | None,
    circuit_seed: int,
    block_hash: str,
    backend_name: str,
    num_qubits: int,
    depth: int,
    shots: int,
    salt_hex: str,
) -> bytes:
    """Serialización canónica (JSON con claves ordenadas, sin espacios)
    de todo lo que se compromete. Cualquiera con los mismos datos obtiene
    los mismos bytes."""
    data = {
        "version": COMMITMENT_VERSION,
        "counts": dict(sorted(counts.items())),
        "job_id": job_id,
        "circuit_seed": circuit_seed,
        "block_hash": block_hash,
        "backend_name": backend_name,
        "num_qubits": num_qubits,
        "depth": depth,
        "shots": shots,
        "salt": salt_hex,
    }
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def commitment_digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _run_openssl(args: list[str], input_bytes: bytes | None = None) -> bytes:
    try:
        proc = subprocess.run(
            ["openssl", *args], input=input_bytes, capture_output=True, check=False, timeout=30
        )
    except FileNotFoundError as exc:
        raise TimestampError("No se encontró `openssl` en el sistema.") from exc
    if proc.returncode != 0:
        raise TimestampError(
            f"openssl {' '.join(args[:2])} falló: {proc.stderr.decode(errors='replace').strip()}"
        )
    return proc.stdout


_TIME_RE = re.compile(r"Time stamp:\s*(.+?)\s*$", re.MULTILINE)


def _parse_openssl_time(text: str) -> datetime:
    """`openssl ts -reply -text` imprime p. ej. 'Nov 28 13:50:27 2026 GMT'
    o, con precisión de subsegundos, 'Nov 28 13:50:27.123 2026 GMT'."""
    m = _TIME_RE.search(text)
    if not m:
        raise TimestampError("La respuesta de la TSA no contiene 'Time stamp'.")
    raw = m.group(1).replace(" GMT", "")
    raw = re.sub(r"\s+", " ", raw)
    for fmt in ("%b %d %H:%M:%S.%f %Y", "%b %d %H:%M:%S %Y"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise TimestampError(f"Formato de hora de la TSA inesperado: {m.group(1)!r}")


def _token_time(token_der: bytes) -> datetime:
    with tempfile.NamedTemporaryFile(suffix=".tsr") as f:
        f.write(token_der)
        f.flush()
        text = _run_openssl(["ts", "-reply", "-in", f.name, "-text"]).decode(errors="replace")
    if "Status: Granted" not in text:
        raise TimestampError("La TSA no concedió el sello (Status distinto de Granted).")
    return _parse_openssl_time(text)


def request_timestamp(digest_hex: str, tsa_name: str, url: str, timeout: float = 15.0) -> TsaToken:
    """Pide a una TSA que selle `digest_hex` (SHA-256). Comprueba que la
    respuesta es válida y corresponde a ese hash antes de devolverla."""
    query = _run_openssl(["ts", "-query", "-digest", digest_hex, "-sha256", "-cert"])
    try:
        resp = requests.post(
            url, data=query, headers={"Content-Type": "application/timestamp-query"}, timeout=timeout
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise TimestampError(f"No se pudo contactar con la TSA {tsa_name}: {exc}") from exc

    token = TsaToken(
        tsa_name=tsa_name,
        url=url,
        gen_time=_token_time(resp.content).isoformat(),
        token_b64=base64.b64encode(resp.content).decode("ascii"),
    )
    verify_timestamp(token, digest_hex)  # nunca guardar un sello que no verifica
    return token


def timestamp_with_all_tsas(digest_hex: str, timeout: float = 15.0) -> list[TsaToken]:
    """Sella en todas las TSA de `TSA_URLS`. Si falla cualquiera, lanza
    `TimestampError`: un compromiso con un solo sello no cumple D23."""
    return [request_timestamp(digest_hex, name, url, timeout) for name, url in TSA_URLS.items()]


def verify_timestamp(token: TsaToken, digest_hex: str) -> datetime:
    """Verifica con `openssl ts -verify` que el token sella exactamente
    `digest_hex` y que lo firmó la TSA que dice su etiqueta: se verifica
    solo contra la raíz fijada de esa TSA. Devuelve la hora firmada."""
    root = TSA_ROOTS.get(token.tsa_name)
    if root is None:
        raise TimestampError(f"TSA desconocida: {token.tsa_name!r}")
    der = base64.b64decode(token.token_b64)
    with tempfile.NamedTemporaryFile(suffix=".tsr") as f:
        f.write(der)
        f.flush()
        _run_openssl([
            "ts", "-verify", "-digest", digest_hex, "-in", f.name, "-CAfile", str(root),
        ])
    signed_time = _token_time(der)
    if signed_time.isoformat() != token.gen_time:
        raise TimestampError(
            f"La hora guardada ({token.gen_time}) no coincide con la firmada ({signed_time.isoformat()})."
        )
    return signed_time


def latest_time(tokens: list[TsaToken]) -> datetime:
    """La hora más tardía de todos los sellos: la ronda de drand tiene que
    ser posterior a TODOS, no solo a uno."""
    if not tokens:
        raise TimestampError("No hay sellos.")
    return max(datetime.fromisoformat(t.gen_time) for t in tokens)
