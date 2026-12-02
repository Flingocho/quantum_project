"""Verificación del XEB de la prueba en Nighthawk.

- Hasta --sv-max qubits (27 en 6 GB): vector de estado en GPU, todas las
  mediciones, XEB normalizado (vale también a poca profundidad).
- Por encima: red tensorial (quimb + cotengra) sobre una muestra de las
  mediciones, XEB lineal 2^n·<p> − 1 (circuitos ya mezclados, profundidad
  16 en rejilla: distribución de Porter-Thomas). Las amplitudes se guardan
  según se calculan: si se corta, se reanuda donde se quedó.

    python spoofing_cost/nighthawk/verificar.py resultados/principal_<backend>.json
    python spoofing_cost/nighthawk/verificar.py resultados/principal_simulador.json --sv-max 16 --cotejar
    python spoofing_cost/nighthawk/verificar.py --bench 6x6 --muestras 20     # tiempo por amplitud

Necesita quimb y cotengra (ver README.md).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from spoofing_cost.nighthawk import comun as C  # noqa: E402
from spoofing_cost.xeb_native.xeb_native import ideal_probs  # noqa: E402

DEV = torch.device("cuda" if torch.cuda.is_available() else "cpu")
AMPS = C.AQUI / "resultados" / "amplitudes"
CACHE_CTG = C.AQUI / "resultados" / "ctg_cache"     # órdenes de contracción (no se versiona)
BUSQUEDA_S = {36: 120, 42: 300, 49: 600, 64: 600}             # búsqueda del orden de contracción (una vez por circuito; con 90 s a 49 q salían órdenes hasta 1000 veces peores)


# ------------------------------------------------------------------ vector de estado
def xeb_sv(qc, bits: list[str]) -> dict:
    n = qc.num_qubits
    with torch.no_grad():
        p = ideal_probs(qc)
        idx = torch.tensor([int(b, 2) for b in bits], device=DEV)
        x = (2 ** n) * p[idx].double()
        den = float((2 ** n) * (p.double() ** 2).sum() - 1)
        num = float(x.mean() - 1)
        sig = float(x.std() / math.sqrt(len(bits)))
        del p
    if DEV.type == "cuda":
        torch.cuda.empty_cache()
    return {"metodo": "vector de estado", "muestras": len(bits), "xeb": num / den, "sigma": sig / den,
            "xeb_sin_normalizar": num}


# ------------------------------------------------------------------ red tensorial
def _quimb():
    try:
        import cotengra as ctg
        import quimb.tensor as qtn
    except ImportError:
        raise SystemExit("Faltan quimb y cotengra: pip install --target <carpeta> quimb cotengra "
                         "y ejecuta con PYTHONPATH=<carpeta> (ver README.md).")
    return qtn, ctg


class RedTensorial:
    """Amplitudes exactas de un circuito por contracción en GPU. El orden de
    contracción se busca una vez y se reutiliza para todas las amplitudes."""

    def __init__(self, qc, busqueda_s: float):
        qtn, ctg = _quimb()
        self.n = qc.num_qubits
        self.circ = qtn.Circuit(self.n)
        for ins in qc.data:
            name = ins.operation.name
            qs = [qc.find_bit(q).index for q in ins.qubits]
            if name in ("rx", "ry", "rz"):
                self.circ.apply_gate(name.upper(), float(ins.operation.params[0]), qs[0])
            elif name == "cx":
                self.circ.apply_gate("CX", *qs)
            elif name not in ("measure", "barrier"):
                raise ValueError(f"puerta no soportada: {name}")
        CACHE_CTG.mkdir(parents=True, exist_ok=True)
        self.opt = ctg.ReusableHyperOptimizer(max_time=busqueda_s, max_repeats=10_000, parallel=8, progbar=False,
                                              directory=str(CACHE_CTG),
                                              slicing_reconf_opts={"target_size": 2 ** 27})   # 1 GB por intermedio; 2^26 es 10 veces más lento

    def probabilidad(self, bits_qiskit: str) -> float:
        # Qiskit escribe el qubit 0 a la derecha; quimb, a la izquierda.
        b = bits_qiskit[::-1]
        reh = self.circ.amplitude_rehearse(b, optimize=self.opt, simplify_sequence="ADCRS")
        tn, tree = reh["tn"], reh["tree"]
        arrays = [torch.as_tensor(np.asarray(t.data), dtype=torch.complex64, device=DEV) for t in tn.tensors]
        amp = tree.contract(arrays, backend="torch")
        amp = complex(amp.item()) if hasattr(amp, "item") else complex(amp)
        del arrays
        return abs(amp) ** 2


def xeb_tn(qc, bits: list[str], k: int, clave: str, semilla_muestra: int = 0) -> dict:
    n = qc.num_qubits
    rng = np.random.default_rng(semilla_muestra)
    elegidas = [bits[i] for i in rng.permutation(len(bits))[:k]]   # muestra al azar, fija y reproducible
    AMPS.mkdir(parents=True, exist_ok=True)
    ruta = AMPS / f"{clave}.json"
    hechas = json.loads(ruta.read_text()) if ruta.exists() else {}
    rt = None
    t0, nuevas = time.time(), 0
    for i, b in enumerate(elegidas):
        if b in hechas:
            continue
        if rt is None:
            rt = RedTensorial(qc, BUSQUEDA_S.get(n, 30))
        hechas[b] = rt.probabilidad(b)
        nuevas += 1
        if nuevas % 20 == 0 or i == len(elegidas) - 1:
            ruta.write_text(json.dumps(hechas))
            el = time.time() - t0
            print(f"  {clave}: {len([x for x in elegidas if x in hechas])}/{k} amplitudes "
                  f"({el / nuevas:.2f} s cada una)", flush=True)
    ruta.write_text(json.dumps(hechas))
    x = np.array([(2 ** n) * hechas[b] for b in elegidas])
    return {"metodo": "red tensorial", "muestras": len(elegidas), "xeb": float(x.mean() - 1),
            "sigma": float(x.std() / math.sqrt(len(x))),
            "s_por_amplitud": round((time.time() - t0) / nuevas, 3) if nuevas else None}


def xeb_sin_aislados(qc, aislados: list[int], probs: dict[str, float]) -> dict:
    """XEB de los qubits entrelazados cuando hay qubits aislados (solo
    puertas de un qubit). Un qubit aislado sale casi ideal y sesga la XEB
    lineal (su distribución no es de Porter-Thomas): se divide cada
    probabilidad por la del bit medido en el aislado, calculada exacta."""
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Statevector
    pq = {}
    for q in aislados:
        uno = QuantumCircuit(1)
        for ins in qc.data:
            qs = [qc.find_bit(x).index for x in ins.qubits]
            if qs == [q]:
                uno.append(ins.operation, [0])
            elif q in qs:
                raise ValueError(f"el qubit {q} no está aislado")
        pq[q] = Statevector(uno).probabilities()
    n = qc.num_qubits - len(aislados)
    x = []
    for b, p in probs.items():
        r = b[::-1]                         # Qiskit: qubit 0 a la derecha
        for q in aislados:
            p = p / pq[q][int(r[q])]
        x.append((2 ** n) * p)
    x = np.array(x)
    return {"qubits_entrelazados": n, "xeb": float(x.mean() - 1), "sigma": float(x.std() / math.sqrt(len(x))),
            "prob_aislados": {str(q): [round(float(v), 4) for v in pq[q]] for q in aislados}}


# ------------------------------------------------------------------ principal
def circuitos_de(datos: dict) -> list[dict]:
    if "circuitos" in datos:
        return datos["circuitos"]
    if "trabajos" in datos:                     # calibrar
        return [c for t in datos["trabajos"] for c in t["circuitos"]]
    if "repeticiones" in datos:                 # cronómetro
        return datos["repeticiones"]
    raise ValueError("Fichero de resultados no reconocido.")


def verificar(ruta: Path, args):
    datos = json.loads(ruta.read_text())
    salida = []
    for c in circuitos_de(datos):
        qc = C.circuito(c["filas"], c["cols"], c["depth"], c["semilla"], c.get("aristas_omitidas", []))
        qc.remove_final_measurements()
        bits = c["bits"]
        clave = f"{datos['fase']}_{datos['backend']}_{c['qubits']}q_d{c['depth']}_{c['semilla']}"
        t0 = time.time()
        if c["qubits"] <= args.sv_max:
            r = xeb_sv(qc, bits)
            if args.cotejar:
                r_tn = xeb_tn(qc, bits, min(args.muestras, 50), clave + "_cotejo")
                p_sv = ideal_probs(qc)
                hechas = json.loads((AMPS / f"{clave}_cotejo.json").read_text())
                difs = [abs(p - float(p_sv[int(b, 2)])) / max(p, 1e-30) for b, p in hechas.items()]
                r["cotejo_red_tensorial"] = {"amplitudes": len(difs), "error_relativo_max": max(difs),
                                             "xeb_tn_muestra": r_tn["xeb"]}
                del p_sv
        else:
            k = args.muestras_crono if datos["fase"] == "cronometro" else args.muestras
            if k <= 0:
                continue
            r = xeb_tn(qc, bits, k, clave)
            if c.get("aislados"):           # la XEB que cuenta es la de los entrelazados
                hechas = json.loads((AMPS / f"{clave}.json").read_text())
                rng = np.random.default_rng(0)
                elegidas = [bits[i] for i in rng.permutation(len(bits))[:k]]
                r["xeb_lineal_con_aislados"] = r["xeb"]
                r.update(xeb_sin_aislados(qc, c["aislados"], {b: hechas[b] for b in elegidas}))
        r.update({k2: c.get(k2) for k2 in ("filas", "cols", "qubits", "depth", "semilla", "puertas_2q",
                                            "lectura_media_calibracion")})
        r["segundos"] = round(time.time() - t0, 1)
        r["unicas"] = len(set(bits)) / len(bits)
        salida.append(r)
        print(f"{c['qubits']:3d} q, prof. {c['depth']:2d}: XEB {r['xeb']:.4f} ± {r['sigma']:.4f} "
              f"({r['metodo']}, {r['muestras']} muestras, {r['segundos']} s)"
              + (f"  cotejo TN: error rel. máx {r['cotejo_red_tensorial']['error_relativo_max']:.1e}"
                 if "cotejo_red_tensorial" in r else ""), flush=True)
    out = ruta.parent / f"verificacion_{ruta.stem}.json"
    out.write_text(json.dumps({"origen": ruta.name, "fase": datos["fase"], "backend": datos["backend"],
                               "fecha": C.ahora(), "circuitos": salida}, indent=1, ensure_ascii=False))
    print(f"guardado: {out.relative_to(C.ROOT)}")


def bench(forma: str, k: int):
    f, c = map(int, forma.lower().split("x"))
    qc = C.circuito(f, c, C.DEPTH, 12345)
    qc.remove_final_measurements()
    rng = np.random.default_rng(1)
    bits = ["".join(rng.choice(["0", "1"], f * c)) for _ in range(k)]
    t0 = time.time()
    rt = RedTensorial(qc, BUSQUEDA_S.get(f * c, 30))
    rt.probabilidad(bits[0])
    t_primera = time.time() - t0
    t1 = time.time()
    for b in bits[1:]:
        rt.probabilidad(b)
    por_amp = (time.time() - t1) / max(k - 1, 1)
    print(json.dumps({"qubits": f * c, "primera_amplitud_s": round(t_primera, 1),
                      "s_por_amplitud": round(por_amp, 3), "amplitudes": k}))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("resultados", nargs="*", type=Path)
    ap.add_argument("--sv-max", type=int, default=27, help="máx. qubits por vector de estado")
    ap.add_argument("--muestras", type=int, default=1000, help="amplitudes por circuito con red tensorial")
    ap.add_argument("--muestras-crono", type=int, default=0, help="ídem para los circuitos del cronómetro")
    ap.add_argument("--cotejar", action="store_true", help="compara red tensorial con vector de estado (≤ sv-max)")
    ap.add_argument("--bench", default=None, help="FILASxCOLS: tiempo por amplitud con bits al azar")
    args = ap.parse_args()
    if args.bench:
        return bench(args.bench, args.muestras)
    for r in args.resultados:
        verificar(r if r.is_absolute() else (Path.cwd() / r), args)


if __name__ == "__main__":
    main()
