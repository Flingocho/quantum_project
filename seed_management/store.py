"""Reserva cifrada de semillas validadas por XEB, con consumo de una sola vez.

Reglas no negociables (ver AGENTS.md):
- Cifrado en reposo de la reserva de semillas.
- Consumo de una sola vez por semilla, con marcado explícito de "gastada".
- No hardcodear credenciales — la clave maestra viene de una variable de
  entorno o de un archivo local no versionado (ver `load_master_key`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .seed_record import XebValidatedSeed

_DEFAULT_STORE_DIR = Path(__file__).resolve().parent / ".seed_store"
_DEFAULT_KEY_FILE = Path(__file__).resolve().parent / ".seed_store_key"
_ENV_VAR = "SEED_STORE_KEY"


class SeedStoreError(RuntimeError):
    pass


class SeedNotFoundError(SeedStoreError):
    pass


class SeedAlreadyConsumedError(SeedStoreError):
    pass


def load_master_key(key_file: Path | None = None) -> bytes:
    """Clave Fernet para cifrar la reserva. Prioridad:

    1. Variable de entorno `SEED_STORE_KEY` (recomendado en producción —
       gestionada por un KMS/HSM real, nunca en el repositorio).
    2. Archivo local `.seed_store_key` (generado automáticamente si no
       existe) — solo para desarrollo/demo, por eso está en .gitignore.
    """
    env_key = os.environ.get(_ENV_VAR)
    if env_key:
        return env_key.encode("ascii")

    key_file = key_file if key_file is not None else _DEFAULT_KEY_FILE
    if key_file.exists():
        return key_file.read_bytes()

    key = Fernet.generate_key()
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_bytes(key)
    key_file.chmod(0o600)
    return key


class SeedStore:
    def __init__(self, storage_dir: Path | None = None, fernet_key: bytes | None = None):
        # Resuelto en el cuerpo (no como default de argumento) para que
        # los tests puedan redirigir _DEFAULT_STORE_DIR con monkeypatch
        # sin que quede "congelado" en la firma desde el import.
        self._dir = storage_dir if storage_dir is not None else _DEFAULT_STORE_DIR
        self._dir.mkdir(parents=True, exist_ok=True)
        self._fernet = Fernet(fernet_key or load_master_key())

    def _path(self, seed_id: str) -> Path:
        return self._dir / f"{seed_id}.enc"

    def save(self, seed: XebValidatedSeed) -> None:
        payload = json.dumps(seed.to_dict()).encode("utf-8")
        self._path(seed.id).write_bytes(self._fernet.encrypt(payload))

    def _read(self, seed_id: str) -> XebValidatedSeed:
        path = self._path(seed_id)
        if not path.exists():
            raise SeedNotFoundError(seed_id)
        try:
            payload = self._fernet.decrypt(path.read_bytes())
        except InvalidToken as exc:
            raise SeedStoreError(
                f"No se pudo descifrar la semilla {seed_id} — clave maestra incorrecta "
                "o archivo corrupto."
            ) from exc
        return XebValidatedSeed.from_dict(json.loads(payload))

    def consume(self, seed_id: str) -> bytes:
        """Descifra la semilla, verifica que no esté ya gastada, la
        marca como consumida (persistiendo el cambio) y devuelve sus
        bits. Lanza `SeedAlreadyConsumedError` si ya se había consumido
        — una semilla nunca se reutiliza.
        """
        from datetime import datetime, timezone

        seed = self._read(seed_id)
        if seed.consumed:
            raise SeedAlreadyConsumedError(seed_id)

        bits = seed.bits
        seed.consumed = True
        seed.consumed_at = datetime.now(timezone.utc).isoformat()
        self.save(seed)
        return bits

    def export_audit(self, seed_id: str) -> dict:
        """Datos para que un tercero audite una semilla (D23): sus bits y
        su registro de auditoría. Solo para semillas YA consumidas:
        revelar una sin usar haría predecible todo el ruido que genere
        (commit-reveal: secreta mientras se usa, auditable después).
        """
        seed = self._read(seed_id)
        if not seed.consumed:
            raise SeedStoreError(
                f"La semilla {seed_id} no está consumida: exportarla revelaría una "
                "semilla todavía utilizable."
            )
        if seed.audit_record is None:
            raise SeedStoreError(
                f"La semilla {seed_id} es anterior a D23 y no tiene registro de auditoría."
            )
        return {
            "seed_id": seed.id,
            "seed_bits_hex": seed.bits.hex(),
            "xeb_score": seed.xeb_score,
            "consumed_at": seed.consumed_at,
            "audit_record": seed.audit_record,
        }

    def delete(self, seed_id: str) -> None:
        """Borra una semilla de la reserva permanentemente (consumida o
        no) — gestión manual explícita, no forma parte del flujo normal
        de consumo de una sola vez.
        """
        path = self._path(seed_id)
        if not path.exists():
            raise SeedNotFoundError(seed_id)
        path.unlink()

    def list_metadata(self) -> list[dict]:
        """Metadata de todas las semillas en la reserva (sin los bits en
        sí) — para mostrar en la interfaz sin exponer material
        criptográfico.
        """
        result = []
        for path in sorted(self._dir.glob("*.enc")):
            seed = self._read(path.stem)
            meta = seed.to_dict()
            meta["num_bits"] = seed.num_bits
            del meta["bits"]
            result.append(meta)
        return result
