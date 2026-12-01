"""Error efectivo por puerta con circuitos NATIVOS (sin SWAP) en IBM Heron.

Elige en el chip un subgrafo conexo de n qubits con buena calibración,
genera circuitos aleatorios cuyas puertas de dos qubits solo usan aristas
físicas de ese subgrafo (colores de aristas alternados por capa), los
ejecuta en un solo trabajo y calcula el XEB con la probabilidad ideal
simulada en GPU (vector de estado, hasta ~27 qubits en 6 GB).
Ajuste: ln XEB ≈ n·ln(1−e_lectura) + G·ln(1−ε)  →  ε = error efectivo por puerta.

    python spoofing_cost/xeb_native/xeb_native.py --simulator     # D6: primero aquí
    python spoofing_cost/xeb_native/xeb_native.py --backend ibm_marrakesh
"""
import argparse, json, math, secrets, sys, time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from qiskit import QuantumCircuit, transpile
from qiskit_ibm_runtime import SamplerV2

PLAN_N, PLAN_D, REPS, SHOTS = [12, 20, 27], [4, 8, 16], 2, 2000
dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")

# ---------------------------------------------------------------- simulación ideal (GPU)
def _rot(name, th):
    c, s = np.cos(th / 2), np.sin(th / 2)
    m = {"rx": [[c, -1j * s], [-1j * s, c]], "ry": [[c, -s], [s, c]],
         "rz": [[np.exp(-1j * th / 2), 0], [0, np.exp(1j * th / 2)]]}[name]
    return torch.tensor(m, dtype=torch.complex64, device=dev)

def ideal_probs(qc):
    n = qc.num_qubits
    st = torch.zeros(2 ** n, dtype=torch.complex64, device=dev); st[0] = 1
    for ins in qc.data:
        name = ins.operation.name
        qs = [qc.find_bit(q).index for q in ins.qubits]
        if name in ("rx", "ry", "rz"):
            q = qs[0]; v = st.view(2 ** (n - 1 - q), 2, 2 ** q); m = _rot(name, float(ins.operation.params[0]))
            x0 = v[:, 0, :].clone(); x1 = v[:, 1, :]
            n1 = m[1, 0] * x0 + m[1, 1] * x1
            v[:, 0, :].copy_(m[0, 0] * x0 + m[0, 1] * x1); v[:, 1, :].copy_(n1); del x0, n1
        elif name == "cx":
            ctl, tgt = qs; v = st.view([2] * n); ac, at = n - 1 - ctl, n - 1 - tgt
            sub = v.select(ac, 1); at2 = at if at < ac else at - 1
            x0 = sub.select(at2, 0).clone(); sub.select(at2, 0).copy_(sub.select(at2, 1)); sub.select(at2, 1).copy_(x0); del x0
    return (st.abs() ** 2)

def xeb(bits, probs, n):
    """XEB lineal NORMALIZADO: (2^n·<p(x)> − 1) / (2^n·Σp² − 1). La fórmula
    sin normalizar solo vale para circuitos ya mezclados (Porter-Thomas);
    a poca profundidad la distribución ideal está concentrada."""
    idx = torch.tensor([int(b, 2) for b in bits], device=dev)   # bitstring de Qiskit = entero little-endian
    num = (2 ** n) * probs[idx].mean() - 1
    den = (2 ** n) * (probs ** 2).sum() - 1
    return float(num / den)

# ---------------------------------------------------------------- subgrafo y circuitos
def pick_subgraph(backend, n):
    t = backend.target
    gate = "cz" if "cz" in t.operation_names else ("ecr" if "ecr" in t.operation_names else "cx")
    err = {}
    for qargs, props in t[gate].items():
        if props is not None and props.error is not None and props.error < 0.05:
            a, b = sorted(qargs); err[(a, b)] = min(err.get((a, b), 1), props.error)
    ro = {q: (t["measure"][(q,)].error or 0.02) for q in range(t.num_qubits) if t["measure"].get((q,))}
    adj = {}
    for (a, b), e in err.items(): adj.setdefault(a, []).append((b, e)); adj.setdefault(b, []).append((a, e))
    best = None
    for start in sorted(adj, key=lambda q: ro.get(q, 1))[:20]:
        chosen = [start]
        while len(chosen) < n:
            cand = [(e + ro.get(b, 0.02), b) for a in chosen for b, e in adj.get(a, []) if b not in chosen]
            if not cand: break
            chosen.append(min(cand)[1])
        if len(chosen) == n:
            edges = [(a, b) for (a, b) in err if a in chosen and b in chosen]
            score = sum(err[e] for e in edges) / len(edges) + sum(ro[q] for q in chosen) / n
            if best is None or score < best[0]: best = (score, chosen, edges)
    _, phys, edges = best
    return phys, edges, gate, {q: ro[q] for q in phys}, {f"{a}-{b}": err[(a, b)] for a, b in edges}

def color_edges(edges):
    colors = []
    for e in edges:
        for c in colors:
            if all(not set(e) & set(f) for f in c): c.append(e); break
        else: colors.append([e])
    return colors

def native_circuit(n, depth, colors_logical, seed):
    rng = np.random.default_rng(seed); qc = QuantumCircuit(n, n); g2 = 0
    for layer in range(depth):
        for q in range(n): getattr(qc, rng.choice(("rx", "ry", "rz")))(float(rng.uniform(0, 2 * np.pi)), q)
        for a, b in colors_logical[layer % len(colors_logical)]: qc.cx(a, b); g2 += 1
    qc.measure(range(n), range(n))
    return qc, g2

# ---------------------------------------------------------------- experimento
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--simulator", action="store_true"); ap.add_argument("--backend", default="ibm_marrakesh")
    args = ap.parse_args()
    from rcs_xeb.backend import get_real_backend
    real = get_real_backend(args.backend)
    if args.simulator:
        from qiskit_aer import AerSimulator
        runner = AerSimulator.from_backend(real); plan_n = [12]; tag = "simulador"
    else:
        runner = real; plan_n = PLAN_N; tag = args.backend

    jobs, meta = [], []
    for n in plan_n:
        phys, edges, gate, ro, e2 = pick_subgraph(real, n)
        idx = {p: i for i, p in enumerate(phys)}
        colors = [[(idx[a], idx[b]) for a, b in c] for c in color_edges(edges)]
        for d in PLAN_D:
            for _ in range(REPS):
                seed = secrets.randbits(32)
                qc, g2 = native_circuit(n, d, colors, seed)
                tq = transpile(qc, backend=real, initial_layout=phys, optimization_level=1, seed_transpiler=1)
                n2 = sum(1 for i in tq.data if i.operation.num_qubits == 2)
                jobs.append(tq); meta.append({"qubits": n, "depth": d, "seed": seed, "g2_logicas": g2, "g2_transpiladas": n2,
                                              "lectura_media": round(float(np.mean(list(ro.values()))), 4),
                                              "error_2q_medio": round(float(np.mean(list(e2.values()))), 5), "fisicos": phys, "_qc": qc})
        print(f"n={n}: subgrafo {phys[:6]}… {len(edges)} aristas, {len(colors)} colores", flush=True)

    t0 = time.time(); job = SamplerV2(mode=runner).run(jobs, shots=SHOTS); res = job.result(); el = time.time() - t0
    usage = None
    try: usage = job.metrics().get("usage", {})
    except Exception: pass
    rows = []
    for m, pub in zip(meta, res):
        bits = pub.data.c.get_bitstrings(); qc = m.pop("_qc")
        with torch.no_grad():
            p = ideal_probs(qc); m["xeb"] = round(xeb(bits, p, qc.num_qubits), 4); del p
        torch.cuda.empty_cache() if dev.type == "cuda" else None
        rows.append(m); print({k: m[k] for k in ("qubits", "depth", "g2_logicas", "g2_transpiladas", "xeb")}, flush=True)

    # ajuste: ln F = n·a + G·b  (a = ln(1−e_lect), b = ln(1−ε))
    ok = [r for r in rows if r["xeb"] > 0.01]
    A = np.array([[r["qubits"], r["g2_logicas"]] for r in ok]); y = np.array([math.log(r["xeb"]) for r in ok])
    (a, b), *_ = np.linalg.lstsq(A, y, rcond=None)
    fit = {"error_lectura_efectivo": round(1 - math.exp(a), 4), "error_por_puerta_efectivo": round(1 - math.exp(b), 5), "puntos": len(ok)}
    print("ajuste:", fit)
    out = {"fecha": datetime.now(timezone.utc).isoformat(), "backend": tag, "job_id": job.job_id() if hasattr(job, "job_id") else None,
           "mediciones": SHOTS, "segundos": round(el, 1), "uso_qpu": usage, "circuitos": rows, "ajuste": fit}
    (Path(__file__).parent / f"resultados_{tag}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))

if __name__ == "__main__":
    main()
