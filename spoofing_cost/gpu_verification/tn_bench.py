"""Una amplitud del circuito RCS en rejilla (profundidad 16) por red
tensorial: cotengra busca el orden de contracción y la GPU contrae.
Uso: tn_bench.py ROWS COLS [segundos_busqueda]"""
import json, math, sys, time
import numpy as np, torch
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
from spoofing_cost.spoofing_cost_curve import grid_circuit, SEED
import quimb.tensor as qtn, cotengra as ctg

rows, cols = int(sys.argv[1]), int(sys.argv[2])
search_s = float(sys.argv[3]) if len(sys.argv) > 3 else 60
qc = grid_circuit(rows, cols, 16, seed=SEED)
n = qc.num_qubits
circ = qtn.Circuit(n)
for ins in qc.data:
    name = ins.operation.name
    qs = [qc.find_bit(q).index for q in ins.qubits]
    if name in ("rx", "ry", "rz"): circ.apply_gate(name.upper(), float(ins.operation.params[0]), qs[0])
    elif name == "cx": circ.apply_gate("CX", *qs)

rng = np.random.default_rng(1)
bits = "".join(rng.choice(["0", "1"], n))
VRAM_ELEMS = 2 ** int(sys.argv[4]) if len(sys.argv) > 4 else 2 ** 27   # ~1 GB por intermedio en complex64, para caber en 6 GB
opt = ctg.HyperOptimizer(max_time=search_s, max_repeats=10_000, parallel=8, progbar=False,
                         slicing_reconf_opts={"target_size": VRAM_ELEMS})
t0 = time.time()
reh = circ.amplitude_rehearse(bits, optimize=opt, simplify_sequence="ADCRS")
t_search = time.time() - t0
tn, tree = reh["tn"], reh["tree"]
out = {"qubits": n, "grid": f"{rows}x{cols}", "search_s": round(t_search, 1),
       "log10_flops": round(math.log10(max(tree.total_flops(), 1)), 2),
       "log2_max_size": round(math.log2(max(tree.max_size(), 1)), 1), "slices": tree.multiplicity}
# Si una amplitud supera ~1e15 operaciones, no se contrae: se extrapola.
if out["log10_flops"] <= float(sys.argv[5] if len(sys.argv) > 5 else 15):
    tn = tn.copy(); tn.apply_to_arrays(lambda x: torch.as_tensor(np.asarray(x), dtype=torch.complex64, device="cuda"))
    arrays = [t.data for t in tn.tensors]
    torch.cuda.synchronize(); t1 = time.time()
    amp = tree.contract(arrays, backend="torch")
    torch.cuda.synchronize()
    out["amp_s"] = round(time.time() - t1, 3)
    out["amp"] = complex(amp.item()) if hasattr(amp, "item") else complex(amp)
    out["bits"] = bits
    out["gflops_s"] = round(tree.total_flops() * 8 / max(out["amp_s"], 1e-9) / 1e9, 1)  # aprox. (1 flop compleja ≈ 8 reales)
print(json.dumps(out, default=str), flush=True)
