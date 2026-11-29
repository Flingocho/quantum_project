"""Publicación de cada compromiso en Rekor (registro de transparencia de
Sigstore) antes de conocer drand — cierra el "hueco 1" de D23 (ver D24 en
docs/DECISIONS.md).

El hueco: con solo los sellos de las TSA, el operador podía sellar un
intento, ver la ronda de drand y, si la semilla no le convenía, no
apuntarlo en el registro (que escribe él). Selección retrospectiva otra
vez, como en D18.

El arreglo:
1. El proyecto firma cada compromiso con una clave ECDSA P-256 cuya parte
   pública está fijada en el repo (`rekor_public_key.pem`), y lo publica
   en Rekor como entrada `hashedrekord`. Rekor es público y de solo
   añadir: una entrada publicada no se puede borrar.
2. La ronda de drand es la primera posterior al más tardío de los sellos:
   las dos TSA y la hora de integración en Rekor. Cualquier decisión
   tomada viendo drand llega cuando el compromiso ya es público.
3. El auditor enumera TODAS las entradas de esa clave en Rekor y exige que
   cada una aparezca en el registro público de intentos
   (`seed_pool/generation_log.json`), aceptada o rechazada. Un intento
   descartado en secreto queda a la vista. Un compromiso firmado con otra
   clave no vale para generar una semilla.

Lo que NO resuelve:
- La búsqueda por clave de Rekor (su índice) no tiene garantía
  criptográfica de completitud. La garantía fuerte exige recorrer o
  monitorizar el log entero; aquí se usa el índice y se dice así.
- Abortar ANTES de publicar en Rekor no da ventaja (aún no se conoce la
  ronda de drand), así que no hace falta cubrirlo.
- Quien tenga la clave privada puede publicar en nombre del proyecto; si
  se filtra, hay que rotarla y decirlo.

Instancias: producción (`rekor.sigstore.dev`) para hardware real; staging
(`rekor.sigstage.dev`), la instancia de pruebas de Sigstore, para el modo
simulador y los tests. Todo lo publicado en cualquiera de las dos es
público y permanente: por eso nunca se publica nada salvo un hash con sal.
"""

from __future__ import annotations

import base64
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

REKOR_URLS: dict[str, str] = {
    "production": "https://rekor.sigstore.dev",
    "staging": "https://rekor.sigstage.dev",
}

_DIR = Path(__file__).resolve().parent
# Claves públicas de cada instancia de Rekor, descargadas de
# /api/v1/log/publicKey el 2026-11-28. Su SHA-256 (DER) es el logID:
# production c0d23d6a…9591801d, staging d32f30a3…a1bea496.
_REKOR_LOG_KEYS = {name: _DIR / "rekor_keys" / f"{name}.pem" for name in REKOR_URLS}
# Clave del proyecto: la pública se versiona, la privada no (.gitignore).
PUBLIC_KEY_PATH = _DIR / "rekor_public_key.pem"
PRIVATE_KEY_PATH = _DIR / ".rekor_signing_key.pem"


class RekorError(RuntimeError):
    """Fallo al publicar, obtener o verificar una entrada de Rekor."""


@dataclass
class RekorEntry:
    instance: str  # "production" | "staging"
    uuid: str
    log_index: int
    integrated_time: str  # ISO-8601 UTC
    log_id: str
    body_b64: str
    signed_entry_timestamp_b64: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> RekorEntry:
        return cls(**d)

    @property
    def time(self) -> datetime:
        return datetime.fromisoformat(self.integrated_time)


# --- Clave del proyecto -------------------------------------------------

def init_signing_key(
    public_path: Path = PUBLIC_KEY_PATH, private_path: Path = PRIVATE_KEY_PATH
) -> None:
    """Crea la clave del proyecto. Solo si no existe ninguna de las dos
    partes: cambiar la clave fijada en el repo sin decirlo invalidaría la
    comprobación de completitud."""
    if public_path.exists() or private_path.exists():
        raise RekorError(f"Ya existe una clave ({public_path} o {private_path}); no se sobrescribe.")
    key = ec.generate_private_key(ec.SECP256R1())
    private_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    private_path.chmod(0o600)
    public_path.write_bytes(_public_pem(key))


def _public_pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def load_signing_key(
    public_path: Path = PUBLIC_KEY_PATH, private_path: Path = PRIVATE_KEY_PATH
) -> ec.EllipticCurvePrivateKey:
    """Clave privada del proyecto, comprobando que corresponde a la
    pública fijada en el repo."""
    if not private_path.exists():
        raise RekorError(
            f"Falta la clave privada {private_path}. Solo la tiene la máquina que genera la "
            "reserva; si es la primera vez, ejecuta `generate_pool.py --init-rekor-key`."
        )
    key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
    if not public_path.exists() or _public_pem(key) != public_path.read_bytes():
        raise RekorError("La clave privada no corresponde a la clave pública fijada en el repo.")
    return key


def pinned_public_pem(public_path: Path = PUBLIC_KEY_PATH) -> bytes:
    return public_path.read_bytes()


# --- Publicar y verificar -----------------------------------------------

def _hashedrekord(digest_hex: str, signature: bytes, public_pem: bytes) -> dict:
    return {
        "apiVersion": "0.0.1",
        "kind": "hashedrekord",
        "spec": {
            "data": {"hash": {"algorithm": "sha256", "value": digest_hex}},
            "signature": {
                "content": base64.b64encode(signature).decode("ascii"),
                "publicKey": {"content": base64.b64encode(public_pem).decode("ascii")},
            },
        },
    }


def _entry_from_response(instance: str, data: dict) -> RekorEntry:
    try:
        uuid, e = next(iter(data.items()))
        return RekorEntry(
            instance=instance,
            uuid=uuid,
            log_index=int(e["logIndex"]),
            integrated_time=datetime.fromtimestamp(int(e["integratedTime"]), tz=timezone.utc).isoformat(),
            log_id=str(e["logID"]),
            body_b64=str(e["body"]),
            signed_entry_timestamp_b64=str(e["verification"]["signedEntryTimestamp"]),
        )
    except (StopIteration, KeyError, TypeError, ValueError) as exc:
        raise RekorError(f"Respuesta de Rekor con formato inesperado: {exc}") from exc


def publish_commitment(
    digest_hex: str,
    instance: str,
    key: ec.EllipticCurvePrivateKey | None = None,
    public_pem: bytes | None = None,
    timeout: float = 20.0,
) -> RekorEntry:
    """Firma `digest_hex` con la clave del proyecto y lo publica en Rekor.
    Verifica la entrada devuelta antes de aceptarla."""
    key = key if key is not None else load_signing_key()
    public_pem = public_pem if public_pem is not None else pinned_public_pem()
    signature = key.sign(bytes.fromhex(digest_hex), ec.ECDSA(Prehashed(hashes.SHA256())))
    try:
        resp = requests.post(
            f"{REKOR_URLS[instance]}/api/v1/log/entries",
            json=_hashedrekord(digest_hex, signature, public_pem),
            timeout=timeout,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise RekorError(f"No se pudo publicar en Rekor ({instance}): {exc}") from exc
    entry = _entry_from_response(instance, resp.json())
    verify_entry(entry, digest_hex, public_pem)
    return entry


def fetch_entry(instance: str, uuid: str, timeout: float = 20.0) -> RekorEntry:
    try:
        resp = requests.get(f"{REKOR_URLS[instance]}/api/v1/log/entries/{uuid}", timeout=timeout)
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise RekorError(f"No se pudo obtener la entrada {uuid} de Rekor: {exc}") from exc
    return _entry_from_response(instance, resp.json())


def _body(entry: RekorEntry) -> dict:
    try:
        return json.loads(base64.b64decode(entry.body_b64))
    except (ValueError, TypeError) as exc:
        raise RekorError(f"Cuerpo de la entrada ilegible: {exc}") from exc


def entry_digest(entry: RekorEntry) -> str:
    body = _body(entry)
    if body.get("kind") != "hashedrekord":
        raise RekorError(f"Entrada de tipo {body.get('kind')!r}, se esperaba hashedrekord.")
    return body["spec"]["data"]["hash"]["value"]


def verify_entry(entry: RekorEntry, digest_hex: str, public_pem: bytes) -> datetime:
    """Comprueba, sin fiarse de la API:
    - que la entrada sella exactamente `digest_hex`,
    - que está firmada por la clave del proyecto fijada en el repo,
    - y que Rekor firmó su hora de integración (signed entry timestamp)
      con la clave de esa instancia, también fijada en el repo.
    Devuelve la hora de integración."""
    body = _body(entry)
    if entry_digest(entry) != digest_hex:
        raise RekorError("La entrada de Rekor sella otro hash.")
    sig = body["spec"]["signature"]
    if base64.b64decode(sig["publicKey"]["content"]) != public_pem:
        raise RekorError("La entrada de Rekor está firmada con otra clave, no la fijada en el repo.")
    project_key = serialization.load_pem_public_key(public_pem)
    try:
        project_key.verify(
            base64.b64decode(sig["content"]), bytes.fromhex(digest_hex),
            ec.ECDSA(Prehashed(hashes.SHA256())),
        )
    except InvalidSignature as exc:
        raise RekorError("La firma del proyecto sobre el compromiso no es válida.") from exc

    canonical = json.dumps(
        {
            "body": entry.body_b64,
            "integratedTime": int(entry.time.timestamp()),
            "logID": entry.log_id,
            "logIndex": entry.log_index,
        },
        sort_keys=True, separators=(",", ":"),
    ).encode()
    rekor_key = serialization.load_pem_public_key(_REKOR_LOG_KEYS[entry.instance].read_bytes())
    try:
        rekor_key.verify(
            base64.b64decode(entry.signed_entry_timestamp_b64), canonical, ec.ECDSA(hashes.SHA256())
        )
    except InvalidSignature as exc:
        raise RekorError("La firma de Rekor sobre la hora de integración no es válida.") from exc
    return entry.time


def list_entry_uuids_for_key(instance: str, public_pem: bytes, timeout: float = 20.0) -> list[str]:
    """Todas las entradas que el índice de Rekor asocia a la clave. El
    índice no tiene garantía criptográfica de completitud (ver arriba)."""
    try:
        resp = requests.post(
            f"{REKOR_URLS[instance]}/api/v1/index/retrieve",
            json={"publicKey": {"format": "x509",
                                "content": base64.b64encode(public_pem).decode("ascii")}},
            timeout=timeout,
        )
        resp.raise_for_status()
        return list(resp.json())
    except (requests.RequestException, ValueError) as exc:
        raise RekorError(f"No se pudo consultar el índice de Rekor: {exc}") from exc
