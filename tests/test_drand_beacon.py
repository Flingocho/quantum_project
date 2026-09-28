from seed_management.drand_beacon import DrandRound, fetch_latest_drand_round


def test_drand_round_randomness_bytes_matches_hex():
    r = DrandRound(round=1, randomness_hex="00" * 31 + "ff", signature_hex="ab")
    assert r.randomness_bytes == b"\x00" * 31 + b"\xff"
    assert len(r.randomness_bytes) == 32


def test_fetch_latest_drand_round_fetches_real_round():
    # Requiere conexión a internet (API pública de drand). Si esto falla
    # de forma consistente, revisar seed_management/drand_beacon.py —
    # mismo criterio que test_get_public_seed_fetches_real_block en
    # tests/test_public_seed.py.
    r = fetch_latest_drand_round(timeout=10.0)
    assert r.round > 0
    assert len(r.randomness_hex) == 64
    assert len(r.randomness_bytes) == 32
