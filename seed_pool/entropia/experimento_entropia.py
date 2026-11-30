"""Experimento de entropía con la secuencia completa de mediciones.

Circuitos RCS NUEVOS y distintos (semilla de circuito aleatoria por
circuito), en un solo trabajo con SamplerV2, pidiendo las mediciones una a
una (get_bitstrings). No genera semillas ni publica nada en Rekor.

    python seed_pool/entropia/experimento_entropia.py --simulator   # D6: primero aquí
    python seed_pool/entropia/experimento_entropia.py --backend ibm_marrakesh
"""
import argparse, json, math, secrets, sys, time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from qiskit import transpile
from qiskit_ibm_runtime import SamplerV2
from rcs_xeb.circuits import generate_rcs_batch
from rcs_xeb.xeb import ideal_probabilities, xeb_fidelity

PLAN = [(8, 6), (12, 4), (16, 4)]   # (qubits, nº de circuitos)
DEPTH, SHOTS = 16, 2000

def mcv_90b(cmax, N):
    ph = cmax / N
    return -math.log2(min(1.0, ph + 2.576 * math.sqrt(ph * (1 - ph) / (N - 1))))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simulator", action="store_true")
    ap.add_argument("--backend", default="ibm_marrakesh")
    args = ap.parse_args()
    if args.simulator:
        from qiskit_aer import AerSimulator
        backend, name = AerSimulator(), "aer_simulator (ideal)"
    else:
        from rcs_xeb.backend import get_real_backend
        backend = get_real_backend(args.backend); name = args.backend

    circs, meta = [], []
    for n, k in PLAN:
        for _ in range(k):
            cs = secrets.randbits(32)                       # circuito nuevo e imprevisible
            c = generate_rcs_batch(n, DEPTH, 1, seed=cs)[0]
            circs.append(c); meta.append({"qubits": n, "circuit_seed": cs})
    tc = transpile(circs, backend=backend, optimization_level=1, seed_transpiler=1)
    t0 = time.time()
    job = SamplerV2(mode=backend).run(tc, shots=SHOTS)
    res = job.result()
    elapsed = time.time() - t0
    job_id = job.job_id() if hasattr(job, "job_id") else None
    usage = None
    try: usage = job.metrics().get("usage", {})
    except Exception: pass

    rows, raw = [], []
    for c, m, pub in zip(circs, meta, res):
        bits = pub.data.c.get_bitstrings()
        counts = {}
        for b in bits: counts[b] = counts.get(b, 0) + 1
        n, N = m["qubits"], len(bits)
        p = [v / N for v in counts.values()]
        shannon = -sum(x * math.log2(x) for x in p)
        hmin90b = mcv_90b(max(counts.values()), N)
        ideal = ideal_probabilities(c)
        xeb = xeb_fidelity(counts, ideal, n)
        ip = list(ideal.values())
        rows.append({**m, "xeb": round(xeb, 3), "distintos": len(counts),
                     "shannon_por_medicion": round(shannon, 2), "min_90b_por_medicion": round(hmin90b, 2),
                     "min_ideal_por_medicion": round(-math.log2(max(ip)), 2),
                     "secuencia_min_bits": round(N * hmin90b)})
        raw.append({**m, "bitstrings": bits})
    out = {"fecha": datetime.now(timezone.utc).isoformat(), "backend": name, "job_id": job_id,
           "profundidad": DEPTH, "mediciones": SHOTS, "segundos_total": round(elapsed, 1), "uso_qpu": usage, "circuitos": rows}
    tag = "simulador" if args.simulator else name
    d = Path(__file__).parent
    (d / f"experimento_{tag}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    (d / f"experimento_{tag}_mediciones.json").write_text(json.dumps(raw))
    for r in rows: print(r)
    print("job:", job_id, "| uso:", usage, "| segundos:", round(elapsed, 1))

if __name__ == "__main__":
    main()
