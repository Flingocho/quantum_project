"""Verificación por vector de estado en GPU (PyTorch, complex64) de los
circuitos RCS en rejilla de spoofing_cost (misma construcción, profundidad 16).
Verificar = simular una vez el estado completo y leer las probabilidades de
los resultados medidos (2000 shots): coste ≈ una simulación."""
import json, sys, time
import numpy as np
import torch

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
from spoofing_cost.spoofing_cost_curve import grid_circuit, SEED

dev = torch.device("cuda")

def rot(name, th):
    c, s = np.cos(th / 2), np.sin(th / 2)
    if name == "rx": m = [[c, -1j * s], [-1j * s, c]]
    elif name == "ry": m = [[c, -s], [s, c]]
    else: m = [[np.exp(-1j * th / 2), 0], [0, np.exp(1j * th / 2)]]
    return torch.tensor(m, dtype=torch.complex64, device=dev)

def simulate(qc):
    n = qc.num_qubits
    st = torch.zeros(2 ** n, dtype=torch.complex64, device=dev); st[0] = 1
    for ins in qc.data:
        name = ins.operation.name
        qs = [qc.find_bit(q).index for q in ins.qubits]
        if name in ("rx", "ry", "rz"):
            q = qs[0]; a, b = 2 ** (n - 1 - q), 2 ** q
            v = st.view(a, 2, b)
            m = rot(name, float(ins.operation.params[0]))
            x0 = v[:, 0, :].clone()
            x1 = v[:, 1, :]
            new1 = m[1, 0] * x0 + m[1, 1] * x1
            v[:, 0, :].mul_(m[0, 0]).add_(x1, alpha=1) if False else v[:, 0, :].copy_(m[0, 0] * x0 + m[0, 1] * x1)
            v[:, 1, :].copy_(new1)
            del x0, new1
        elif name == "cx":
            ctl, tgt = qs
            # índice little-endian de Qiskit: bit q = eje (n-1-q) en la vista de n ejes
            v = st.view([2] * n)
            ac, at = n - 1 - ctl, n - 1 - tgt
            sub = v.select(ac, 1)
            at2 = at if at < ac else at - 1
            x0 = sub.select(at2, 0).clone()
            sub.select(at2, 0).copy_(sub.select(at2, 1))
            sub.select(at2, 1).copy_(x0)
            del x0
    torch.cuda.synchronize()
    return st

SIZES = json.loads(sys.argv[2]) if len(sys.argv) > 2 else [(4, 4), (5, 5), (3, 9), (4, 7)]
res = []
for rows, cols in SIZES:
    qc = grid_circuit(rows, cols, 16, seed=SEED)
    n = qc.num_qubits
    torch.cuda.empty_cache(); torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    try:
        st = simulate(qc)
        probs = (st.abs() ** 2)
        idx = torch.randint(0, 2 ** n, (2000,), device=dev)
        _ = probs[idx].sum().item()
        dt = time.time() - t0
        peak = torch.cuda.max_memory_allocated() / 2**30
        res.append({"qubits": n, "grid": f"{rows}x{cols}", "seconds": round(dt, 3), "peak_gb": round(peak, 2), "norm": round(float(probs.sum()), 4)})
    except torch.cuda.OutOfMemoryError:
        res.append({"qubits": n, "grid": f"{rows}x{cols}", "error": "sin memoria en la GPU"})
    print(res[-1], flush=True)
    del qc
    st = probs = None
json.dump(res, open(sys.argv[1], "w"), indent=1)
