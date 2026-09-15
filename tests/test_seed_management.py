import tempfile
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from seed_management.drbg import HmacDrbg
from seed_management.extraction import (
    DEFAULT_MAX_XEB,
    DEFAULT_MIN_XEB,
    SeedExtractionError,
    extract_certified_seed,
)
from seed_management.store import (
    SeedAlreadyConsumedError,
    SeedNotFoundError,
    SeedStore,
)

_SAMPLE_COUNTS = {"0110": 500, "1001": 480, "0000": 20}


def _make_seed(xeb_score: float = 1.02):
    return extract_certified_seed(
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


def test_extract_certified_seed_within_range():
    seed = _make_seed(xeb_score=1.02)
    assert seed.num_bits == 512
    assert not seed.consumed


def test_extract_certified_seed_deterministic_from_same_counts():
    seed_a = extract_certified_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual"
    )
    seed_b = extract_certified_seed(
        _SAMPLE_COUNTS, 1.0, 4, 20, "aer_simulator", "manual"
    )
    # Mismos counts -> mismo extractor de entropía (aunque el id sea
    # distinto, generado aparte).
    assert seed_a.bits == seed_b.bits


@pytest.mark.parametrize("bad_score", [DEFAULT_MIN_XEB - 0.01, DEFAULT_MAX_XEB + 0.01, 0.0, 5.0])
def test_extract_certified_seed_rejects_out_of_range_xeb(bad_score):
    with pytest.raises(SeedExtractionError):
        _make_seed(xeb_score=bad_score)


def test_extract_certified_seed_rejects_empty_counts():
    with pytest.raises(SeedExtractionError):
        extract_certified_seed({}, 1.0, 4, 20, "aer_simulator", "manual")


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
