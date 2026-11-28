"""Tests de D26: registro de cada decisión de la defensa y su verificación.

Sin red y sin escribir en el repo: el registro, los modelos, las fotos y
las auditorías van a un directorio temporal, y Rekor es el falso de
`conftest.py`. La semilla es una real ya consumida y publicada en
`seed_pool/auditorias/`.
"""

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
import torch
from cryptography.fernet import Fernet

from seed_management import inference_log as il
from seed_management.audit import audit_passed
from seed_management.drbg import HmacDrbg
from seed_management.extraction import extract_xeb_validated_seed
from seed_management.inference_audit import verify_inference
from seed_management.store import SeedStore

ROOT = Path(__file__).resolve().parent.parent
REAL_AUDITS = ROOT / "seed_pool" / "auditorias"
FIRST_D24 = "2d1d09eb-423e-4ea8-bdfe-249c20aecb10"   # 1.ª del lote, consumida en pruebas
SECOND_D24 = "3936d50d-9073-446b-925f-7ea22903e59c"  # 2.ª del lote


def test_hashing_drbg_hashes_exactly_the_bytes_delivered():
    drbg = il.HashingDrbg(HmacDrbg(entropy=b"x" * 64).generate)
    chunks = [drbg.generate(n) for n in (10, 33, 7)]
    assert drbg.sha256 == hashlib.sha256(b"".join(chunks)).hexdigest()
    assert drbg.num_bytes == 50


def test_record_digest_is_deterministic_and_covers_the_decision():
    kw = dict(sequence=1, seed_id="s", seed_commitment_sha256="c", model_sha256="m",
              input_sha256="i", sigma=0.045, num_samples=200, noise_sha256="n",
              noise_num_bytes=10, votes_per_label={3: 150, 7: 50}, winning_label=3,
              decided_at="2026-11-28T18:00:00+00:00")
    a = il.build_record(**kw)
    assert il.record_digest(a) == il.record_digest(il.build_record(**kw))
    b = il.build_record(**{**kw, "votes_per_label": {3: 149, 7: 51}})
    assert il.record_digest(a) != il.record_digest(b)


def test_next_seed_follows_generation_order(tmp_path):
    store = SeedStore(storage_dir=tmp_path / "store", fernet_key=Fernet.generate_key())
    seeds = [extract_xeb_validated_seed({"01": 5}, 1.0, 2, 1, "ibm_marrakesh", "bitcoin",
                                        audit_record={"commitment_sha256": "0"}) for _ in range(3)]
    for s in seeds:
        store.save(s)
    log = tmp_path / "gen.json"
    order = [seeds[2].id, seeds[0].id, seeds[1].id]
    log.write_text(json.dumps([
        {"accepted": True, "seed_id": sid, "protocol_version": "D24-x"} for sid in order
    ]))
    assert il.next_seed_in_order(store, log)["id"] == seeds[2].id
    store.consume(seeds[2].id)
    assert il.next_seed_in_order(store, log)["id"] == seeds[0].id


def test_log_inference_never_blocks_and_marks_unpublished(tmp_path):
    def broken_publish(digest, instance):
        from seed_management.rekor_log import RekorError
        raise RekorError("sin red")

    path = tmp_path / "log.json"
    rec = {"sequence": 1}
    e = il.log_inference(rec, instance="production", path=path, publish=broken_publish)
    assert e["rekor_entry"] is None and "sin red" in e["publish_error"]
    assert json.loads(path.read_text())[0]["record_sha256"] == il.record_digest(rec)


# ---------------------------------------------------------------------
# De punta a punta: registrar una decisión real y verificarla
# ---------------------------------------------------------------------

@pytest.fixture
def recorded_decision(tmp_path, fake_rekor):
    audits = tmp_path / "audits"
    audits.mkdir()
    for sid in (FIRST_D24, SECOND_D24):
        shutil.copy(REAL_AUDITS / f"{sid}.json", audits / f"{sid}.json")
    seed = json.loads((audits / f"{SECOND_D24}.json").read_text())

    from dp_smoothing.model import FaceIdentityClassifier
    from dp_smoothing.smoothing import randomized_smoothing_predict

    torch.manual_seed(0)
    model = FaceIdentityClassifier().eval()
    image = torch.rand(1, 1, 64, 64)
    fp = il.model_fingerprint(model)
    il.save_model_head(model, fp, tmp_path / "models")
    input_sha, _ = il.save_input(image, tmp_path / "inputs")

    drbg = il.HashingDrbg(HmacDrbg(entropy=bytes.fromhex(seed["seed_bits_hex"])).generate)
    result = randomized_smoothing_predict(model, image, drbg.generate, sigma=0.045,
                                          num_samples=20, num_examples=0)
    record = il.build_record(
        sequence=1, seed_id=SECOND_D24,
        seed_commitment_sha256=seed["audit_record"]["commitment_sha256"],
        model_sha256=fp, input_sha256=input_sha, sigma=0.045, num_samples=20,
        noise_sha256=drbg.sha256, noise_num_bytes=drbg.num_bytes,
        votes_per_label=result.votes_per_label, winning_label=result.winning_label,
    )
    entry = il.log_inference(
        record, instance="staging", path=tmp_path / "log.json",
        publish=lambda digest, inst: fake_rekor(digest, datetime.now(timezone.utc)),
    )
    kwargs = dict(audits_dir=audits, models_dir=tmp_path / "models", inputs_dir=tmp_path / "inputs",
                  public_pem=fake_rekor.project_pem, online=False,
                  seed_audit_kwargs={"ibm_check": False, "check_xeb": False})
    return entry, kwargs


def _names_failed(checks):
    return {c.name for c in checks if c.ok is False}


def test_recorded_decision_passes(recorded_decision):
    entry, kw = recorded_decision
    checks = verify_inference(entry, [entry], **kw)
    assert audit_passed(checks), _names_failed(checks)


def test_changed_result_is_detected(recorded_decision):
    entry, kw = recorded_decision
    rec = dict(entry["record"])
    winner = rec["winning_label"]
    rec["votes_per_label"] = {str(winner + 1): rec["num_samples"]}
    rec["winning_label"] = winner + 1
    # Aunque se republique el registro alterado con un hash coherente, la
    # decisión recalculada desde la semilla no coincide.
    forged = {**entry, "record": rec, "record_sha256": il.record_digest(rec)}
    assert "decisión recalculada = la publicada" in _names_failed(verify_inference(forged, [forged], **kw))


def test_other_noise_is_detected(recorded_decision):
    entry, kw = recorded_decision
    rec = {**entry["record"], "noise_sha256": "ab" * 32}
    forged = {**entry, "record": rec}
    failed = _names_failed(verify_inference(forged, [forged], **kw))
    assert {"registro íntegro", "ruido = el derivado de la semilla"} <= failed


def test_skipping_a_seed_is_detected(recorded_decision):
    entry, kw = recorded_decision
    # Si la 1.ª semilla no estuviera publicada como consumida fuera de una
    # decisión, usar la 2.ª sería saltársela.
    (kw["audits_dir"] / f"{FIRST_D24}.json").unlink()
    assert "siguiente semilla en orden" in _names_failed(verify_inference(entry, [entry], **kw))
