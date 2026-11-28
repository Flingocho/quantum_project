"""Tests de D24: publicación de cada compromiso en Rekor y comprobación de
completitud. La lógica se prueba sin red con un Rekor falso (ver
`conftest.py::fake_rekor`); un único test publica de verdad en Rekor
staging, la instancia de pruebas de Sigstore (nunca en producción).
"""

import hashlib
import secrets
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from seed_management.audit import audit_completeness, audit_passed
from seed_management.rekor_log import (
    RekorError,
    entry_digest,
    fetch_entry,
    init_signing_key,
    list_entry_uuids_for_key,
    load_signing_key,
    publish_commitment,
    verify_entry,
)

_NOW = datetime(2026, 11, 28, 14, 0, 0, tzinfo=timezone.utc)


def _digest():
    return hashlib.sha256(secrets.token_bytes(32)).hexdigest()


# ---------------------------------------------------------------------
# Verificación de una entrada (sin red)
# ---------------------------------------------------------------------

def test_valid_entry_verifies_and_returns_integrated_time(fake_rekor):
    d = _digest()
    entry = fake_rekor(d, _NOW)
    assert verify_entry(entry, d, fake_rekor.project_pem) == _NOW
    assert entry_digest(entry) == d


def test_entry_for_other_digest_is_rejected(fake_rekor):
    entry = fake_rekor(_digest(), _NOW)
    with pytest.raises(RekorError, match="otro hash"):
        verify_entry(entry, _digest(), fake_rekor.project_pem)


def test_entry_signed_with_other_key_is_rejected(fake_rekor):
    other = ec.generate_private_key(ec.SECP256R1())
    other_pem = other.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    d = _digest()
    entry = fake_rekor(d, _NOW, signer=other, signer_pem=other_pem)
    with pytest.raises(RekorError, match="otra clave"):
        verify_entry(entry, d, fake_rekor.project_pem)


def test_tampered_integrated_time_breaks_rekor_signature(fake_rekor):
    # Antedatar la publicación (para que parezca anterior a drand) rompe
    # la firma de Rekor sobre la hora.
    d = _digest()
    entry = fake_rekor(d, _NOW)
    backdated = replace(entry, integrated_time=(_NOW - timedelta(minutes=5)).isoformat())
    with pytest.raises(RekorError, match="hora de integración"):
        verify_entry(backdated, d, fake_rekor.project_pem)


# ---------------------------------------------------------------------
# Completitud (sin red)
# ---------------------------------------------------------------------

def _completeness(fake_rekor, published_digests, log_digests, declared_in_rekor=()):
    entries = {f"u{i}": fake_rekor(d, _NOW, log_index=i) for i, d in enumerate(published_digests)}
    log = [
        {"commitment_sha256": d,
         "rekor": {"instance": "staging"} if d in declared_in_rekor else None}
        for d in log_digests
    ]
    return audit_completeness(
        log, "staging", public_pem=fake_rekor.project_pem,
        list_uuids=lambda instance, pem: list(entries),
        fetch=lambda instance, uuid: entries[uuid],
    )


def test_completeness_passes_when_every_published_commitment_is_declared(fake_rekor):
    a, b = _digest(), _digest()
    checks = _completeness(fake_rekor, [a, b], [a, b, _digest()])  # uno sin Rekor (anterior)
    assert audit_passed(checks)


def test_completeness_flags_a_hidden_attempt(fake_rekor):
    a, hidden = _digest(), _digest()
    checks = _completeness(fake_rekor, [a, hidden], [a])
    assert not audit_passed(checks)
    assert any(c.ok is False and "sin declarar" in c.detail for c in checks)


def test_completeness_flags_attempt_claiming_rekor_but_missing(fake_rekor):
    a, claimed = _digest(), _digest()
    checks = _completeness(fake_rekor, [a], [a, claimed], declared_in_rekor={a, claimed})
    assert not audit_passed(checks)


# ---------------------------------------------------------------------
# Clave del proyecto (sin red)
# ---------------------------------------------------------------------

def test_init_signing_key_never_overwrites(tmp_path):
    pub, priv = tmp_path / "pub.pem", tmp_path / "priv.pem"
    init_signing_key(pub, priv)
    assert load_signing_key(pub, priv) is not None
    with pytest.raises(RekorError, match="no se sobrescribe"):
        init_signing_key(pub, priv)


def test_load_signing_key_rejects_key_not_matching_pinned(tmp_path):
    pub, priv = tmp_path / "pub.pem", tmp_path / "priv.pem"
    init_signing_key(pub, priv)
    other_pub, other_priv = tmp_path / "pub2.pem", tmp_path / "priv2.pem"
    init_signing_key(other_pub, other_priv)
    with pytest.raises(RekorError, match="no corresponde"):
        load_signing_key(other_pub, priv)


def test_load_signing_key_explains_missing_private_key(tmp_path):
    with pytest.raises(RekorError, match="Falta la clave privada"):
        load_signing_key(tmp_path / "pub.pem", tmp_path / "no-existe.pem")


# ---------------------------------------------------------------------
# Red: una publicación real en Rekor STAGING
# ---------------------------------------------------------------------

def test_publish_to_rekor_staging_verify_and_find_by_key(tmp_path):
    pub, priv = tmp_path / "pub.pem", tmp_path / "priv.pem"
    init_signing_key(pub, priv)
    key, pem = load_signing_key(pub, priv), pub.read_bytes()
    d = _digest()
    entry = publish_commitment(d, "staging", key=key, public_pem=pem)
    assert verify_entry(entry, d, pem) == entry.time
    assert abs((datetime.now(timezone.utc) - entry.time).total_seconds()) < 300
    live = fetch_entry("staging", entry.uuid)
    assert live.body_b64 == entry.body_b64
    assert entry.uuid in list_entry_uuids_for_key("staging", pem)
