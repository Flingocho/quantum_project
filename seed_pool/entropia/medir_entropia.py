"""Entropía de las semillas reales consumidas (seed_pool/auditorias/).

Para cada semilla (8 qubits, 2000 mediciones en IBM Heron):
- entropía por medición: Shannon (con corrección de Miller-Madow) y mínima,
  esta última también con el estimador "most common value" de NIST SP 800-90B;
- la del circuito ideal y la del modelo ruidoso F·ideal + (1−F)·uniforme;
- la entropía mínima del RECUENTO (lo que hoy entra en la semilla: los
  counts ordenados, sin el orden de las mediciones) frente a la de la
  secuencia completa de mediciones.

    python seed_pool/entropia/medir_entropia.py
"""
import json, math, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rcs_xeb.circuits import generate_rcs_batch
from rcs_xeb.xeb import ideal_probabilities

def H(p): return -sum(x * math.log2(x) for x in p if x > 0)
def Hmin(p): return -math.log2(max(p))
def mcv_90b(cmax, N):          # NIST SP 800-90B, 6.3.1 (most common value), 99 % de confianza
    ph = cmax / N
    pu = min(1.0, ph + 2.576 * math.sqrt(ph * (1 - ph) / (N - 1)))
    return -math.log2(pu)
def hist_min_entropy(p, N):
    """−log2 de la probabilidad del recuento más probable (multinomial), aprox.
    por el recuento modal c_i ≈ round(N·p_i) ajustado a suma N."""
    c = [int(N * x) for x in p]
    rest = sorted(range(len(p)), key=lambda i: N * p[i] - c[i], reverse=True)
    for i in rest[: N - sum(c)]: c[i] += 1
    logP = math.lgamma(N + 1) - sum(math.lgamma(k + 1) for k in c) + sum(k * math.log(x) for k, x in zip(c, p) if k)
    return -logP / math.log(2)

rows = []
for f in sorted((ROOT / "seed_pool" / "auditorias").glob("*.json")):
    a = json.loads(f.read_text())["audit_record"]
    n, N = a["num_qubits"], a["shots"]
    K = 2 ** n
    counts = a["counts"]
    emp = [counts.get(format(i, f"0{n}b"), 0) / N for i in range(K)]
    m = sum(1 for x in emp if x > 0)
    circ = generate_rcs_batch(n, a["depth"], 1, seed=a["circuit_seed"])[0]
    ip = ideal_probabilities(circ)
    ideal = [ip.get(format(i, f"0{n}b"), 0.0) for i in range(K)]
    F = max(0.0, min(1.0, a["xeb_score"]))
    noisy = [F * x + (1 - F) / K for x in ideal]
    rows.append({
        "seed": f.stem[:8], "backend": a["backend_name"], "xeb": round(a["xeb_score"], 3),
        "shannon_emp": round(H(emp) + (m - 1) / (2 * N * math.log(2)), 2),
        "min_emp": round(Hmin(emp), 2), "min_90b": round(mcv_90b(max(counts.values()), N), 2),
        "shannon_ideal": round(H(ideal), 2), "min_ideal": round(Hmin(ideal), 2), "min_noisy_model": round(Hmin(noisy), 2),
        "hist_min_bits": round(hist_min_entropy(noisy, N)),
        "seq_min_bits": round(N * mcv_90b(max(counts.values()), N)),
    })

keys = ["seed", "backend", "xeb", "shannon_emp", "min_emp", "min_90b", "shannon_ideal", "min_ideal", "min_noisy_model", "hist_min_bits", "seq_min_bits"]
print(" | ".join(keys))
for r in rows: print(" | ".join(str(r[k]) for k in keys))
avg = lambda k: round(sum(r[k] for r in rows) / len(rows), 2)
summary = {k: avg(k) for k in keys[2:]}
print("media | | " + " | ".join(str(summary[k]) for k in keys[2:]))
out = {"generated": "2026-12-01", "hardware": "IBM Heron (ibm_marrakesh, ibm_kingston, ibm_fez), 8 qubits, profundidad 16, 2000 mediciones",
       "units": "entropías por medición en bits (máximo 8); hist_min_bits y seq_min_bits en bits por semilla",
       "rows": rows, "mean": summary}
(Path(__file__).parent / "resultados.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
