import hashlib
import tempfile
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from seed_management.drbg import HmacDrbg
from seed_management.extraction import (
    DEFAULT_MAX_XEB,
    DEFAULT_MIN_XEB,
    SeedExtractionError,
    extract_xeb_validated_seed,
)
from seed_management.managed_drbg import ManagedDrbg, SeedStoreExhaustedError
from seed_management.seed_record import XebValidatedSeed
from seed_management.store import (
    SeedAlreadyConsumedError,
    SeedNotFoundError,
    SeedStore,
)

_SAMPLE_COUNTS = {"0110": 500, "1001": 480, "0000": 20}


def _make_seed(xeb_score: float = 1.02):
    return extract_xeb_validated_seed(
        _SAMPLE_COUNTS,
        xeb_score=xeb_score,
        num_qubits=4,
        depth=20,
        backend_name="aer_simulator",
        circuit_seed_source="public",
    )


# ---------------------------------------------------------------------
# extraction.py
# ---------------------------------------------------------------------


def test_extract_xeb_validated_seed_within_range():
    seed = _make_seed(xeb_score=1.02)
    assert seed.num_bits == 512
    assert not seed.consumed


def test_extract_xeb_validated_seed_deterministic_from_same_counts():
    seed_a = extract_xeb_validated_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual"
    )
    seed_b = extract_xeb_validated_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual"
    )
    # Mismos counts -> mismo extractor de entropía (aunque el id sea
    # distinto, generado aparte).
    assert seed_a.bits == seed_b.bits


@pytest.mark.parametrize("bad_score", [DEFAULT_MIN_XEB - 0.01, DEFAULT_MAX_XEB + 0.01, 0.0, 5.0])
def test_extract_xeb_validated_seed_rejects_out_of_range_xeb(bad_score):
    with pytest.raises(SeedExtractionError):
        _make_seed(xeb_score=bad_score)


def test_extract_xeb_validated_seed_rejects_empty_counts():
    with pytest.raises(SeedExtractionError):
        extract_xeb_validated_seed({}, 1.0, 4, 20, "aer_simulator", "manual")


def test_extract_xeb_validated_seed_extra_entropy_changes_bits():
    # Mismos counts, distinta entropía adicional -> semilla distinta.
    # Es la propiedad que hace útil combinar fuentes (D19): la salida
    # depende de las dos, no solo de la medición cuántica.
    without_extra = extract_xeb_validated_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual"
    )
    with_extra = extract_xeb_validated_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual",
        extra_entropy=b"algo-de-drand-y-bitcoin",
    )
    assert without_extra.bits != with_extra.bits


def test_extract_xeb_validated_seed_extra_entropy_deterministic():
    seed_a = extract_xeb_validated_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual",
        extra_entropy=b"misma-entropia",
    )
    seed_b = extract_xeb_validated_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual",
        extra_entropy=b"misma-entropia",
    )
    assert seed_a.bits == seed_b.bits


def test_extract_xeb_validated_seed_records_extra_entropy_sources_as_metadata():
    seed = extract_xeb_validated_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual",
        extra_entropy=b"...",
        extra_entropy_sources=["drand:round=123", "bitcoin:height=456"],
    )
    assert seed.extra_entropy_sources == ["drand:round=123", "bitcoin:height=456"]
    # No se exponen los bytes de entropía en sí, solo la etiqueta.
    assert "..." not in seed.to_dict()["extra_entropy_sources"]


def test_extract_xeb_validated_seed_defaults_to_no_extra_entropy_sources():
    assert _make_seed().extra_entropy_sources == []


# ---------------------------------------------------------------------
# drbg.py
# ---------------------------------------------------------------------


def test_drbg_requires_minimum_entropy():
    with pytest.raises(ValueError):
        HmacDrbg(entropy=b"too short")


def test_drbg_same_seed_gives_same_first_output():
    entropy = _make_seed().bits
    stream_a = HmacDrbg(entropy=entropy).generate(64)
    stream_b = HmacDrbg(entropy=entropy).generate(64)
    assert stream_a == stream_b


def test_drbg_successive_calls_differ():
    drbg = HmacDrbg(entropy=_make_seed().bits)
    assert drbg.generate(64) != drbg.generate(64)


def test_drbg_output_bit_balance_is_sane():
    drbg = HmacDrbg(entropy=_make_seed().bits)
    data = drbg.generate(50_000)
    total_bits = len(data) * 8
    ones = sum(bin(byte).count("1") for byte in data)
    fraction = ones / total_bits
    assert 0.49 < fraction < 0.51


# ---------------------------------------------------------------------
# store.py
# ---------------------------------------------------------------------


@pytest.fixture
def store():
    with tempfile.TemporaryDirectory() as tmp:
        yield SeedStore(storage_dir=Path(tmp), fernet_key=Fernet.generate_key())


def test_store_save_and_list_metadata_excludes_bits(store):
    seed = _make_seed()
    store.save(seed)
    [meta] = store.list_metadata()
    assert meta["id"] == seed.id
    assert meta["num_bits"] == 512
    assert "bits" not in meta


def test_store_consume_returns_bits_and_marks_consumed(store):
    seed = _make_seed()
    store.save(seed)
    bits = store.consume(seed.id)
    assert bits == seed.bits
    [meta] = store.list_metadata()
    assert meta["consumed"] is True
    assert meta["consumed_at"] is not None


def test_store_consume_twice_raises(store):
    seed = _make_seed()
    store.save(seed)
    store.consume(seed.id)
    with pytest.raises(SeedAlreadyConsumedError):
        store.consume(seed.id)


def test_store_consume_unknown_id_raises(store):
    with pytest.raises(SeedNotFoundError):
        store.consume("does-not-exist")


def test_store_wrong_key_cannot_decrypt(store):
    seed = _make_seed()
    store.save(seed)

    wrong_store = SeedStore(storage_dir=store._dir, fernet_key=Fernet.generate_key())
    with pytest.raises(Exception):  # noqa: B017 - SeedStoreError envuelve InvalidToken
        wrong_store.consume(seed.id)


def test_store_delete_removes_seed(store):
    seed = _make_seed()
    store.save(seed)
    assert len(store.list_metadata()) == 1

    store.delete(seed.id)
    assert store.list_metadata() == []


def test_store_delete_works_on_consumed_seed(store):
    seed = _make_seed()
    store.save(seed)
    store.consume(seed.id)

    store.delete(seed.id)
    assert store.list_metadata() == []


def test_store_delete_unknown_id_raises(store):
    with pytest.raises(SeedNotFoundError):
        store.delete("does-not-exist")


# ---------------------------------------------------------------------
# managed_drbg.py
# ---------------------------------------------------------------------


def _seed_with(seed_id: str, created_at: str, bits: bytes | None = None) -> XebValidatedSeed:
    return XebValidatedSeed(
        id=seed_id,
        bits=bits if bits is not None else hashlib.sha512(seed_id.encode()).digest(),
        xeb_score=1.0,
        num_qubits=4,
        depth=20,
        backend_name="aer_simulator",
        circuit_seed_source="public",
        created_at=created_at,
    )


def test_managed_drbg_does_not_reseed_below_threshold(store):
    bits = hashlib.sha512(b"initial").digest()
    managed = ManagedDrbg(HmacDrbg(entropy=bits), store, reseed_after_bytes=1000)

    managed.generate(500)

    assert managed.reseed_count == 0
    assert managed.bytes_since_seed == 500


def test_managed_drbg_rejects_non_positive_threshold(store):
    bits = hashlib.sha512(b"initial").digest()
    with pytest.raises(ValueError):
        ManagedDrbg(HmacDrbg(entropy=bits), store, reseed_after_bytes=0)


def test_managed_drbg_reseeds_after_crossing_threshold(store):
    initial_bits = hashlib.sha512(b"initial").digest()
    reserve_seed = _seed_with("reserve-1", created_at="2026-01-01T00:00:00+00:00")
    store.save(reserve_seed)

    managed = ManagedDrbg(HmacDrbg(entropy=initial_bits), store, reseed_after_bytes=100)

    managed.generate(60)  # 60 < 100, todavía no cruza el umbral
    assert managed.reseed_count == 0

    managed.generate(60)  # bytes_since_seed pasa a 120, pero el chequeo es antes de generar
    assert managed.reseed_count == 0

    managed.generate(10)  # ahora sí: 120 >= 100 -> reseed antes de este generate()
    assert managed.reseed_count == 1
    assert managed.current_seed_id == "reserve-1"
    assert managed.bytes_since_seed == 10

    [meta] = store.list_metadata()
    assert meta["consumed"] is True


def test_managed_drbg_raises_when_store_exhausted(store):
    initial_bits = hashlib.sha512(b"initial").digest()
    managed = ManagedDrbg(HmacDrbg(entropy=initial_bits), store, reseed_after_bytes=10)

    managed.generate(10)
    with pytest.raises(SeedStoreExhaustedError):
        managed.generate(1)


def test_managed_drbg_picks_oldest_unconsumed_seed_first(store):
    initial_bits = hashlib.sha512(b"initial").digest()
    newer = _seed_with("newer", created_at="2026-01-02T00:00:00+00:00")
    older = _seed_with("older", created_at="2026-01-01T00:00:00+00:00")
    store.save(newer)
    store.save(older)

    managed = ManagedDrbg(HmacDrbg(entropy=initial_bits), store, reseed_after_bytes=10)
    managed.generate(10)
    managed.generate(1)

    assert managed.current_seed_id == "older"


def test_managed_drbg_reseed_actually_changes_output_stream(store):
    shared_bits = hashlib.sha512(b"shared").digest()
    other_bits = hashlib.sha512(b"other").digest()
    store.save(_seed_with("s1", created_at="2026-01-01T00:00:00+00:00", bits=other_bits))

    managed = ManagedDrbg(HmacDrbg(entropy=shared_bits), store, reseed_after_bytes=10)
    baseline = HmacDrbg(entropy=shared_bits)

    # Consumir en paralelo los mismos 10 bytes de las dos fuentes para
    # que sigan alineadas justo antes del punto de reseed.
    assert managed.generate(10) == baseline.generate(10)

    # El siguiente generate() en `managed` dispara un reseed real con
    # `other_bits`; `baseline` sigue con la semilla original sin tocar.
    managed_next = managed.generate(16)
    baseline_next = baseline.generate(16)

    assert managed_next != baseline_next
