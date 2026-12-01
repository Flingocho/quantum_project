"""Comparativa documentada: semilla validada por XEB desde hardware cuántico
REAL de IBM vs. la misma semilla obtenida en AerSimulator (Qiskit
ideal), aplicada al pipeline completo de ataque + defensa del Bloque 3
(reconocimiento facial).

Diseño de la comparación — "fiel" en el sentido de que solo varía UNA
cosa: se genera una única semilla pública (hash del último bloque de
Bitcoin, ver rcs_xeb/public_seed.py) y se construye el MISMO circuito
estructural (idénticos num_qubits/depth/seed) para ambos backends. La
única diferencia entre las dos ramas es el backend de ejecución —
hardware real vs. simulador ideal sin ruido — así que cualquier
diferencia observada en XEB, en la semilla validada por XEB resultante, o en
el comportamiento de randomized smoothing viene de esa única variable.

Parámetros de la parte de hardware real configurables al principio del
archivo (NUM_QUBITS/DEPTH/SHOTS/REAL_BACKEND_NAME) — cada combinación
distinta se acuerda explícitamente con el usuario antes de consumir
cuota de ejecución real (cuenta gratuita, presupuesto limitado) y
escribe en su propia carpeta `output_<qubits>q_depth<depth>/`, sin pisar
corridas anteriores. Historial de corridas y motivo de cada una en
el registro interno de sesiones.

Salida en hardware_comparison/output/:
    circuit_quantum.qasm / .png   — circuito ejecutado en hardware real
    circuit_qiskit.qasm / .png    — mismo circuito en AerSimulator
    clean_image.png / attacked_image.png
    metadata.json                — toda la procedencia numérica, sin
                                    exponer los 512 bits de las semillas
                                    en claro (solo su sha256, siguiendo
                                    el mismo criterio que
                                    nist_sts_validation/)

Ejecutar: ./.venv/bin/python3 hardware_comparison/run_comparison.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import torch
from PIL import Image
from qiskit import qasm3

from dp_smoothing.attack import pgd_targeted_attack
from dp_smoothing.dataset import load_all_faces, load_faces
from dp_smoothing.model import FaceIdentityClassifier
from dp_smoothing.smoothing import certify_radius, randomized_smoothing_predict
from dp_smoothing.train import evaluate_accuracy, train_classifier
from rcs_xeb.backend import get_real_backend, get_simulator_backend
from rcs_xeb.experiment import run_experiment
from rcs_xeb.public_seed import get_public_seed
from seed_management.drbg import HmacDrbg
from seed_management.extraction import extract_xeb_validated_seed

# --- Parámetros del circuito (idénticos en ambas ramas) ---
NUM_QUBITS = 12
DEPTH = 20
SHOTS = 2000
REAL_BACKEND_NAME = "ibm_marrakesh"  # 0 jobs en cola en el momento de elegirlo

# Cada combinación de parámetros va a su propia carpeta — no se pisa el
# resultado de una corrida anterior con otros num_qubits/depth.
OUT_DIR = Path(__file__).resolve().parent / f"output_{NUM_QUBITS:02d}q_depth{DEPTH}"

# --- Parámetros del Bloque 3 (idénticos en ambas ramas, solo cambia la
# fuente de ruido: DRBG sembrado con la semilla cuántica vs. la semilla
# de simulador) ---
SIGMA = 0.045
SMOOTHING_SAMPLES = 300
CERTIFY_N0 = 100
CERTIFY_N = 1000
CERTIFY_ALPHA = 0.001

ATTACK_SOURCE_IDENTITY = 0
ATTACK_SOURCE_PHOTO = 1  # índice dentro de sus 10 fotos (0-9)
ATTACK_TARGET_IDENTITY = 5
ATTACK_EPSILON = 0.02


def save_circuit(circuit, name: str) -> None:
    (OUT_DIR / f"circuit_{name}.qasm").write_text(qasm3.dumps(circuit))
    fig = circuit.draw(output="mpl", fold=-1)
    fig.savefig(OUT_DIR / f"circuit_{name}.png", dpi=150, bbox_inches="tight")


def save_image(tensor_1x1xHxW: torch.Tensor, path: Path) -> None:
    arr = (tensor_1x1xHxW[0, 0].detach().numpy() * 255).clip(0, 255).astype(np.uint8)
    Image.fromarray(arr).save(path)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_quantum_branch(circuit_seed: int) -> dict:
    print(f"\n== Hardware REAL ({REAL_BACKEND_NAME}) — {NUM_QUBITS} qubits, "
          f"profundidad {DEPTH}, {SHOTS} shots ==")
    print("(consume cuota de ejecución real de la cuenta gratuita)")
    t0 = time.perf_counter()
    backend = get_real_backend(REAL_BACKEND_NAME)
    scores = run_experiment(
        num_qubits=NUM_QUBITS, depth=DEPTH, num_instances=1,
        shots=SHOTS, backend=backend, seed=circuit_seed,
    )
    score = scores[0]
    elapsed = time.perf_counter() - t0
    print(f"XEB (hardware real): {score.xeb_score:.4f}  ({elapsed:.1f}s, incluye cola)")
    print(f"  job_id={score.job_id}  enviado={score.submitted_at}")
    save_circuit(score.circuit, "quantum")
    return {"score": score, "elapsed": elapsed}


def run_qiskit_branch(circuit_seed: int) -> dict:
    print("\n== AerSimulator (Qiskit, ideal, sin ruido) — mismo circuito ==")
    t0 = time.perf_counter()
    backend = get_simulator_backend()
    scores = run_experiment(
        num_qubits=NUM_QUBITS, depth=DEPTH, num_instances=1,
        shots=SHOTS, backend=backend, seed=circuit_seed,
    )
    score = scores[0]
    elapsed = time.perf_counter() - t0
    print(f"XEB (simulador ideal): {score.xeb_score:.4f}  ({elapsed:.1f}s)")
    save_circuit(score.circuit, "qiskit")
    return {"score": score, "elapsed": elapsed}


def validate_and_report(counts, xeb_score, backend_name, seed_source):
    seed = extract_xeb_validated_seed(
        counts=counts, xeb_score=xeb_score, num_qubits=NUM_QUBITS, depth=DEPTH,
        backend_name=backend_name, circuit_seed_source=seed_source,
    )
    print(f"  Semilla validada por XEB: id={seed.id}  sha256(bits)={sha256_hex(seed.bits)}")
    return seed


def run_dp_smoothing_branch(label: str, seed_bits: bytes, model, attacked_image, attack_l2):
    print(f"\n== Bloque 3 con la semilla {label} ==")
    drbg_vote = HmacDrbg(entropy=seed_bits, personalization=f"{label}-vote".encode())
    vote = randomized_smoothing_predict(
        model, attacked_image, drbg_vote.generate,
        sigma=SIGMA, num_samples=SMOOTHING_SAMPLES, num_examples=0,
    )
    print(f"  Voto mayoritario ({SMOOTHING_SAMPLES} muestras): clase #{vote.winning_label} "
          f"({vote.winning_votes}/{vote.num_samples} votos) — {vote.votes_per_label}")

    drbg_certify = HmacDrbg(entropy=seed_bits, personalization=f"{label}-certify".encode())
    t0 = time.perf_counter()
    cert = certify_radius(
        model, attacked_image, drbg_certify.generate,
        sigma=SIGMA, n0=CERTIFY_N0, n=CERTIFY_N, alpha=CERTIFY_ALPHA,
    )
    cert_elapsed = time.perf_counter() - t0
    if cert.abstained:
        print(f"  CERTIFY: ABSTAIN (pA_lower={cert.p_a_lower_bound:.3f}) en {cert_elapsed:.1f}s")
    else:
        covered = cert.radius >= attack_l2
        print(f"  CERTIFY: clase #{cert.predicted_label}, radio L2={cert.radius:.4f} "
              f"({(1 - CERTIFY_ALPHA):.1%} confianza) en {cert_elapsed:.1f}s — "
              f"{'CUBRE' if covered else 'NO cubre'} el ataque (L2={attack_l2:.4f})")

    return {
        "vote": {
            "winning_label": vote.winning_label,
            "winning_votes": vote.winning_votes,
            "num_samples": vote.num_samples,
            "votes_per_label": vote.votes_per_label,
        },
        "certify": {
            "abstained": cert.abstained,
            "predicted_label": cert.predicted_label,
            "radius": cert.radius,
            "p_a_lower_bound": cert.p_a_lower_bound,
            "n0": cert.n0,
            "n": cert.n,
            "alpha": cert.alpha,
            "elapsed_seconds": cert_elapsed,
            "covers_attack": (cert.radius >= attack_l2) if not cert.abstained else None,
        },
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    metadata: dict = {}

    # --- Paso 1: semilla pública del CIRCUITO (qué circuito se ejecuta,
    # no la semilla validada por XEB final) — compartida por las dos ramas
    # para que el circuito sea estructuralmente idéntico. ---
    print("== Paso 1: semilla pública del circuito (hash de Bitcoin) ==")
    pub = get_public_seed(timeout=15.0)
    print(f"Bloque #{pub.block_height}, hash {pub.block_hash}")
    print(f"Semilla de circuito derivada (SHA-256 del hash, primeros 4 bytes): {pub.seed}")
    metadata["public_circuit_seed"] = {
        "block_height": pub.block_height,
        "block_hash": pub.block_hash,
        "derived_seed": pub.seed,
        "source": pub.source,
        "explanation": (
            "Decide QUÉ circuito RCS se genera (mismo en ambas ramas), no "
            "la semilla validada por XEB final de cada rama — ver "
            "rcs_xeb/public_seed.py y D11 en docs/DECISIONS.md."
        ),
    }
    metadata["circuit_params"] = {"num_qubits": NUM_QUBITS, "depth": DEPTH, "shots": SHOTS}

    # --- Paso 2: las dos ramas, mismo circuito, distinto backend ---
    quantum = run_quantum_branch(pub.seed)
    qiskit_ = run_qiskit_branch(pub.seed)

    metadata["quantum_run"] = {
        "backend": REAL_BACKEND_NAME,
        "xeb_score": quantum["score"].xeb_score,
        "elapsed_seconds": quantum["elapsed"],
        "job_id": quantum["score"].job_id,
        "submitted_at": quantum["score"].submitted_at,
        "counts": quantum["score"].counts,
    }
    metadata["qiskit_run"] = {
        "backend": "aer_simulator",
        "xeb_score": qiskit_["score"].xeb_score,
        "elapsed_seconds": qiskit_["elapsed"],
        "job_id": qiskit_["score"].job_id,
        "submitted_at": qiskit_["score"].submitted_at,
        "counts": qiskit_["score"].counts,
    }

    # --- Paso 3: validar ambas semillas ---
    print("\n== Paso 3: validar ambas semillas (XEB dentro de [0.5, 1.5]) ==")
    seed_quantum = validate_and_report(
        quantum["score"].counts, quantum["score"].xeb_score, REAL_BACKEND_NAME, pub.source
    )
    seed_qiskit = validate_and_report(
        qiskit_["score"].counts, qiskit_["score"].xeb_score, "aer_simulator", pub.source
    )
    metadata["quantum_run"]["xeb_seed_id"] = seed_quantum.id
    metadata["quantum_run"]["xeb_seed_sha256"] = sha256_hex(seed_quantum.bits)
    metadata["qiskit_run"]["xeb_seed_id"] = seed_qiskit.id
    metadata["qiskit_run"]["xeb_seed_sha256"] = sha256_hex(seed_qiskit.bits)

    # --- Paso 4: modelo (idéntico al que usa la demo en vivo) ---
    print("\n== Paso 4: entrenar el clasificador (mismo procedimiento que ui/app.py) ==")
    X_train, X_test, y_train, y_test = load_faces()
    model = FaceIdentityClassifier()
    train_classifier(model, X_train, y_train, epochs=200, lr=1e-2)
    test_accuracy = evaluate_accuracy(model, X_test, y_test)
    print(f"Precisión en test (limpio): {test_accuracy:.1%}")
    metadata["model"] = {"clean_test_accuracy": test_accuracy}

    # --- Paso 5: ataque PGD dirigido, UNA sola vez (no depende de la
    # semilla de defensa — el ataque es el mismo para ambas ramas) ---
    print(f"\n== Paso 5: ataque PGD (identidad #{ATTACK_SOURCE_IDENTITY} foto "
          f"{ATTACK_SOURCE_PHOTO} -> objetivo #{ATTACK_TARGET_IDENTITY}, "
          f"epsilon={ATTACK_EPSILON}) ==")
    all_images, all_labels = load_all_faces()
    source_idx = ATTACK_SOURCE_IDENTITY * 10 + ATTACK_SOURCE_PHOTO
    clean_image = all_images[source_idx : source_idx + 1]
    save_image(clean_image, OUT_DIR / "clean_image.png")

    with torch.no_grad():
        clean_pred = model(clean_image).argmax(dim=1).item()
    print(f"Predicción limpia: clase #{clean_pred} "
          f"({'correcta' if clean_pred == ATTACK_SOURCE_IDENTITY else 'YA INCORRECTA sin ataque'})")

    attacked_image = pgd_targeted_attack(
        model, clean_image, target_label=ATTACK_TARGET_IDENTITY,
        epsilon=ATTACK_EPSILON, alpha=ATTACK_EPSILON / 10, steps=50,
    )
    save_image(attacked_image, OUT_DIR / "attacked_image.png")

    with torch.no_grad():
        attacked_logits = model(attacked_image)
        attacked_pred = attacked_logits.argmax(dim=1).item()
        attacked_conf = torch.softmax(attacked_logits, dim=1)[0, attacked_pred].item()
    attack_l2 = torch.linalg.norm((attacked_image - clean_image).flatten(), ord=2).item()
    print(f"Predicción atacada: clase #{attacked_pred} (confianza {attacked_conf:.1%}), "
          f"distancia L2 real = {attack_l2:.4f}")

    metadata["attack"] = {
        "source_identity": ATTACK_SOURCE_IDENTITY,
        "source_photo_index": ATTACK_SOURCE_PHOTO,
        "target_identity": ATTACK_TARGET_IDENTITY,
        "epsilon": ATTACK_EPSILON,
        "clean_prediction": clean_pred,
        "attacked_prediction": attacked_pred,
        "attacked_confidence": attacked_conf,
        "attack_success": attacked_pred == ATTACK_TARGET_IDENTITY,
        "l2_distance": attack_l2,
    }

    # --- Paso 6: defensa con las dos semillas, misma imagen atacada ---
    metadata["defense"] = {
        "sigma": SIGMA,
        "smoothing_samples": SMOOTHING_SAMPLES,
        "certify_n0": CERTIFY_N0,
        "certify_n": CERTIFY_N,
        "certify_alpha": CERTIFY_ALPHA,
        "quantum": run_dp_smoothing_branch("quantum", seed_quantum.bits, model, attacked_image, attack_l2),
        "qiskit": run_dp_smoothing_branch("qiskit", seed_qiskit.bits, model, attacked_image, attack_l2),
    }

    (OUT_DIR / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False))
    print(f"\n== Hecho — resultados completos en {OUT_DIR}/metadata.json ==")


if __name__ == "__main__":
    main()
