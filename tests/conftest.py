import base64
import json
from datetime import datetime

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

from seed_management import rekor_log


def _pem(key):
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


@pytest.fixture
def fake_rekor(tmp_path, monkeypatch):
    """Rekor "falso" sin red: sustituye la clave fijada de la instancia
    staging por una clave de test y devuelve un constructor de entradas
    firmadas igual que las firmaría Rekor (cuerpo hashedrekord + signed
    entry timestamp sobre el JSON canónico)."""
    log_key = ec.generate_private_key(ec.SECP256R1())
    log_key_path = tmp_path / "fake_rekor.pem"
    log_key_path.write_bytes(_pem(log_key))
    monkeypatch.setitem(rekor_log._REKOR_LOG_KEYS, "staging", log_key_path)

    project_key = ec.generate_private_key(ec.SECP256R1())
    project_pem = _pem(project_key)

    def make(digest_hex: str, when: datetime, log_index: int = 1,
             signer=None, signer_pem: bytes | None = None) -> rekor_log.RekorEntry:
        signer = signer or project_key
        signer_pem = signer_pem or project_pem
        sig = signer.sign(bytes.fromhex(digest_hex), ec.ECDSA(Prehashed(hashes.SHA256())))
        body_b64 = base64.b64encode(json.dumps(
            rekor_log._hashedrekord(digest_hex, sig, signer_pem), separators=(",", ":")
        ).encode()).decode()
        integrated = int(when.timestamp())
        log_id = "fake-log-id"
        canonical = json.dumps(
            {"body": body_b64, "integratedTime": integrated, "logID": log_id, "logIndex": log_index},
            sort_keys=True, separators=(",", ":"),
        ).encode()
        set_b64 = base64.b64encode(log_key.sign(canonical, ec.ECDSA(hashes.SHA256()))).decode()
        return rekor_log.RekorEntry(
            instance="staging", uuid=f"uuid-{log_index}", log_index=log_index,
            integrated_time=datetime.fromtimestamp(integrated, tz=when.tzinfo).isoformat(),
            log_id=log_id, body_b64=body_b64, signed_entry_timestamp_b64=set_b64,
        )

    make.project_key = project_key
    make.project_pem = project_pem
    return make
