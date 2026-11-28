"""Tests de D23: compromiso de los counts con sello RFC 3161 antes de drand.

Los tests marcados como "red" llaman a las TSA y a drand de verdad, igual
que `test_drand_beacon.py`: no se simula lo que se quiere comprobar.
"""

import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
from cryptography.fernet import Fernet

from rcs_xeb.public_seed import derive_seed_from_hash
from seed_management.audit import audit_passed, build_audit_record, verify_audit_record
from seed_management.drand_beacon import (
    DRAND_GENESIS_TIME,
    DRAND_PERIOD_SECONDS,
    DRAND_ROUND_MARGIN_SECONDS,
    fetch_drand_round,
    first_round_after,
    round_time,
)
from seed_management.extraction import combine_seed_bits, extract_xeb_validated_seed
from seed_management.store import SeedStore, SeedStoreError
from seed_management.timestamp_commit import (
    TSA_URLS,
    TimestampError,
    _parse_openssl_time,
    commitment_digest,
    commitment_payload,
    latest_time,
    new_salt,
    timestamp_with_all_tsas,
    verify_timestamp,
)

_COUNTS = {"0110": 500, "1001": 480, "0000": 20}
_BLOCK_HASH = "00000000000000000001" + "ab" * 22
_CIRCUIT_SEED = derive_seed_from_hash(_BLOCK_HASH)


def _payload(counts=_COUNTS, salt="00" * 32, job_id="job-1"):
    return commitment_payload(counts, job_id, _CIRCUIT_SEED, _BLOCK_HASH, "aer_simulator", 4, 20, 1000, salt)


# ---------------------------------------------------------------------
# Compromiso (sin red)
# ---------------------------------------------------------------------

def test_commitment_is_deterministic_and_order_independent():
    reordered = dict(reversed(list(_COUNTS.items())))
    assert _payload() == _payload(counts=reordered)
    assert commitment_digest(_payload()) == commitment_digest(_payload(counts=reordered))


def test_commitment_changes_with_counts_salt_and_job():
    base = commitment_digest(_payload())
    assert commitment_digest(_payload(counts={**_COUNTS, "0000": 21})) != base
    assert commitment_digest(_payload(salt="11" * 32)) != base
    assert commitment_digest(_payload(job_id="job-2")) != base


def test_new_salt_is_random_256_bits():
    a, b = new_salt(), new_salt()
    assert len(a) == 64 and a != b


def test_parse_openssl_time_with_and_without_fraction():
    assert _parse_openssl_time("Time stamp: Nov 28 13:50:27 2026 GMT\n") == datetime(
        2026, 11, 28, 13, 50, 27, tzinfo=timezone.utc
    )
    assert _parse_openssl_time("Time stamp: Nov  8 13:50:27.250 2026 GMT\n") == datetime(
        2026, 11, 8, 13, 50, 27, 250000, tzinfo=timezone.utc
    )


def test_latest_time_requires_tokens():
    with pytest.raises(TimestampError):
        latest_time([])


# ---------------------------------------------------------------------
# Regla de la ronda de drand (sin red)
# ---------------------------------------------------------------------

@pytest.mark.parametrize("offset", [0.0, 0.5, 1.0, 1.999, 2.0, 2.001, 17.3, 27.9, 28.0, 29.99])
def test_first_round_after_is_the_first_round_past_the_margin(offset):
    base = DRAND_GENESIS_TIME + 6_000_000 * DRAND_PERIOD_SECONDS
    t = datetime.fromtimestamp(base + offset, tz=timezone.utc)
    r = first_round_after(t)
    threshold = t + timedelta(seconds=DRAND_ROUND_MARGIN_SECONDS)
    assert round_time(r) > threshold
    assert round_time(r - 1) <= threshold


def test_round_time_matches_genesis_and_period():
    assert round_time(1).timestamp() == DRAND_GENESIS_TIME
    assert round_time(3).timestamp() == DRAND_GENESIS_TIME + 2 * DRAND_PERIOD_SECONDS


# ---------------------------------------------------------------------
# Reserva: exportar solo semillas consumidas con registro (sin red)
# ---------------------------------------------------------------------

def _store():
    return SeedStore(storage_dir=Path(tempfile.mkdtemp()), fernet_key=Fernet.generate_key())


def _seed(audit_record):
    return extract_xeb_validated_seed(
        _COUNTS, xeb_score=1.0, num_qubits=4, depth=20, backend_name="aer_simulator",
        circuit_seed_source="public", audit_record=audit_record,
    )


def test_export_audit_refuses_unconsumed_seed():
    store = _store()
    seed = _seed({"version": "D23-v1"})
    store.save(seed)
    with pytest.raises(SeedStoreError, match="no está consumida"):
        store.export_audit(seed.id)


def test_export_audit_refuses_seed_without_record():
    store = _store()
    seed = _seed(None)
    store.save(seed)
    store.consume(seed.id)
    with pytest.raises(SeedStoreError, match="anterior a D23"):
        store.export_audit(seed.id)


def test_export_audit_returns_bits_after_consumption():
    store = _store()
    seed = _seed({"version": "D23-v1"})
    store.save(seed)
    store.consume(seed.id)
    exported = store.export_audit(seed.id)
    assert exported["seed_bits_hex"] == seed.bits.hex()
    assert exported["audit_record"] == {"version": "D23-v1"}


def test_seed_without_audit_record_still_loads():
    # Las semillas anteriores a D23 no tienen el campo: deben seguir leyéndose.
    store = _store()
    seed = _seed(None)
    d = seed.to_dict()
    del d["audit_record"]
    from seed_management.seed_record import XebValidatedSeed

    assert XebValidatedSeed.from_dict(d).audit_record is None


# ---------------------------------------------------------------------
# Red: TSA reales, drand real, auditoría de punta a punta
# ---------------------------------------------------------------------

def test_drand_chain_parameters_match_published_info():
    info = requests.get("https://api.drand.sh/info", timeout=10).json()
    assert info["genesis_time"] == DRAND_GENESIS_TIME
    assert info["period"] == DRAND_PERIOD_SECONDS


def test_both_tsas_seal_and_verify_and_reject_other_digest():
    digest = commitment_digest(_payload(salt=new_salt()))
    tokens = timestamp_with_all_tsas(digest)
    assert {t.tsa_name for t in tokens} == set(TSA_URLS)
    for t in tokens:
        when = verify_timestamp(t, digest)
        assert abs((datetime.now(timezone.utc) - when).total_seconds()) < 300
        with pytest.raises(TimestampError):
            verify_timestamp(t, "00" * 32)


def test_end_to_end_audit_passes_and_detects_tampering(fake_rekor):
    salt = new_salt()
    payload_args = dict(
        counts=_COUNTS, salt_hex=salt, job_id="job-1",
        submitted_at=(datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat(),
        circuit_seed=_CIRCUIT_SEED,
        block_height=1, block_hash=_BLOCK_HASH, backend_name="aer_simulator",
        num_qubits=4, depth=20, shots=1000, xeb_score=1.0,
    )
    digest = commitment_digest(_payload(salt=salt))
    tokens = timestamp_with_all_tsas(digest)
    # Publicación en Rekor (falso, sin red: ver test_rekor_log.py para la real).
    rekor_entry = fake_rekor(digest, latest_time(tokens))
    audit_kwargs = dict(online=False, check_xeb=False, public_pem=fake_rekor.project_pem,
                        ibm_check=False)

    # Ronda ya publicada (anterior al sello) solo para que el test no
    # tenga que esperar: el control de orden DEBE fallar con ella.
    past = fetch_drand_round(first_round_after(latest_time(tokens)) - 10)
    record = build_audit_record(
        **payload_args, tsa_tokens=tokens, rekor_entry=rekor_entry,
        drand_round=past.round, drand_randomness_hex=past.randomness_hex,
    )
    bits = combine_seed_bits(_COUNTS, past.randomness_bytes + bytes.fromhex(_BLOCK_HASH)).hex()
    checks = {c.name: c for c in verify_audit_record(record, bits, **audit_kwargs)}
    assert checks["compromiso"].ok
    assert checks["publicado en Rekor"].ok
    assert checks["sello freetsa"].ok and checks["sello digicert"].ok
    assert checks["semilla = SHA-512(counts ‖ drand ‖ Bitcoin)"].ok
    assert checks["ronda de drand posterior al sello"].ok is False  # ronda elegida "a mano"

    # Con la ronda que marca la regla, el orden cuadra (no se consulta
    # drand en línea porque esa ronda todavía no existe).
    good_round = first_round_after(latest_time(tokens))
    record_ok = {**record, "drand_round": good_round}
    checks_ok = verify_audit_record(record_ok, bits, **audit_kwargs)
    assert audit_passed(checks_ok)

    # Un count alterado rompe compromiso y semilla.
    tampered = {**record_ok, "counts": {**_COUNTS, "0000": 21}}
    names_failed = {c.name for c in verify_audit_record(tampered, bits, **audit_kwargs)
                    if c.ok is False}
    assert {"compromiso", "semilla = SHA-512(counts ‖ drand ‖ Bitcoin)"} <= names_failed


# ---------------------------------------------------------------------
# D25: etiqueta de la TSA ligada a su raíz, y hora de envío
# ---------------------------------------------------------------------

def test_seal_relabelled_as_other_tsa_is_rejected():
    # Red: un sello real de FreeTSA, etiquetado como DigiCert, no verifica.
    digest = commitment_digest(_payload(salt=new_salt()))
    free = next(t for t in timestamp_with_all_tsas(digest) if t.tsa_name == "freetsa")
    relabelled = type(free)(tsa_name="digicert", url=TSA_URLS["digicert"],
                            gen_time=free.gen_time, token_b64=free.token_b64)
    with pytest.raises(TimestampError):
        verify_timestamp(relabelled, digest)


def test_unknown_tsa_is_rejected():
    from seed_management.timestamp_commit import TsaToken

    with pytest.raises(TimestampError, match="desconocida"):
        verify_timestamp(TsaToken("otra", "https://x", _NOW_ISO, "AA=="), "00" * 32)


def test_submit_time_must_precede_the_seal():
    from seed_management.audit import _check_ibm_job
    from seed_management.timestamp_commit import TsaToken

    seal = TsaToken("freetsa", TSA_URLS["freetsa"], _NOW_ISO, "AA==")
    before = {"submitted_at": "2026-11-28T13:59:30+00:00", "job_id": "x", "backend_name": "b", "counts": {}}
    after = {**before, "submitted_at": "2026-11-28T14:05:00+00:00"}
    ok = {c.name: c.ok for c in _check_ibm_job(before, [seal], ibm_check=False)}
    bad = {c.name: c.ok for c in _check_ibm_job(after, [seal], ibm_check=False)}
    assert ok["hora de envío coherente con el sello"] is True
    assert bad["hora de envío coherente con el sello"] is False
    missing = _check_ibm_job({**before, "submitted_at": None}, [seal], ibm_check=False)
    assert missing[0].ok is False


_NOW_ISO = "2026-11-28T14:00:00+00:00"
