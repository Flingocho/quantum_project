import numpy as np

from rcs_xeb.circuits import generate_rcs_circuit
from rcs_xeb.xeb import ideal_probabilities, xeb_fidelity


def test_generate_rcs_circuit_shape():
    qc = generate_rcs_circuit(num_qubits=6, depth=4, seed=0)
    assert qc.num_qubits == 6
    assert qc.num_clbits == 6


def test_ideal_probabilities_normalised():
    qc = generate_rcs_circuit(num_qubits=6, depth=4, seed=0)
    probs = ideal_probabilities(qc)
    assert len(probs) == 2**6
    assert abs(sum(probs.values()) - 1.0) < 1e-9


def test_xeb_fidelity_uncorrelated_counts_is_near_zero():
    # Control negativo: bitstrings uniformemente al azar no deben
    # correlacionar con la distribución ideal del circuito, así que el
    # XEB score debe acercarse a 0 (ver D10 en docs/DECISIONS.md).
    qc = generate_rcs_circuit(num_qubits=6, depth=4, seed=0)
    probs = ideal_probabilities(qc)

    rng = np.random.default_rng(0)
    counts: dict[str, int] = {}
    for _ in range(20000):
        bitstring = "".join(rng.choice(["0", "1"], size=6))
        counts[bitstring] = counts.get(bitstring, 0) + 1

    score = xeb_fidelity(counts, probs, num_qubits=6)
    assert abs(score) < 0.2


def test_xeb_fidelity_ideal_samples_near_one():
    # Muestrear directamente de la distribución ideal debe dar XEB
    # cercano a 1 (la identidad matemática de la métrica).
    qc = generate_rcs_circuit(num_qubits=6, depth=12, seed=1)
    probs = ideal_probabilities(qc)

    rng = np.random.default_rng(1)
    bitstrings = list(probs.keys())
    weights = np.array(list(probs.values()))
    samples = rng.choice(bitstrings, size=20000, p=weights)
    counts: dict[str, int] = {}
    for bs in samples:
        counts[bs] = counts.get(bs, 0) + 1

    score = xeb_fidelity(counts, probs, num_qubits=6)
    assert 0.5 < score < 1.5
