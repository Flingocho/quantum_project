from rcs_xeb.public_seed import derive_seed_from_hash, get_public_seed


def test_derive_seed_from_hash_is_deterministic():
    block_hash = "0" * 63 + "1"
    assert derive_seed_from_hash(block_hash) == derive_seed_from_hash(block_hash)


def test_derive_seed_from_hash_differs_for_different_hashes():
    seed_a = derive_seed_from_hash("0" * 63 + "1")
    seed_b = derive_seed_from_hash("0" * 63 + "2")
    assert seed_a != seed_b


def test_derive_seed_from_hash_fits_32_bits():
    block_hash = "f" * 64
    seed = derive_seed_from_hash(block_hash)
    assert 0 <= seed < 2**32


def test_get_public_seed_fetches_real_block():
    # Requiere conexión a internet (API pública de Blockstream). Si esto
    # falla de forma consistente, revisar rcs_xeb/public_seed.py.
    public_seed = get_public_seed(timeout=10.0)
    assert public_seed.block_height > 0
    assert len(public_seed.block_hash) == 64
    assert 0 <= public_seed.seed < 2**32
