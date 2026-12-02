"""Piezas comunes de la prueba en Nighthawk: circuitos en rejilla nativa,
elección de la zona del chip, presupuesto y lectura de lo facturado.

Nada de aquí genera semillas ni escribe en Rekor: es una medida.
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from qiskit import QuantumCircuit, transpile  # noqa: E402

from spoofing_cost.spoofing_cost_curve import grid_circuit  # noqa: E402

AQUI = Path(__file__).resolve().parent
DEPTH = 16

# ------------------------------------------------------------------ presupuesto
# Pay-As-You-Go: 96 $/min de QPU, facturado por segundo (dic 2026).
USD_POR_SEGUNDO = 1.60
EUR_A_USD = 1.10          # conservador: si el euro vale más, sobra margen
TOPE_EUR = 50.0
# Tope de trabajo del script por debajo del de 50 €: IBM puede redondear.
TOPE_SEGUNDOS = 30.0

# Modelo de coste antes de medir nada en Nighthawk (conservador). En Heron,
# 14 circuitos × 2000 mediciones = 10 s → 0,36 ms por medición con todo.
COSTE_POR_DEFECTO = {"fijo_por_trabajo_s": 2.0, "por_medicion_s": 0.0005, "origen": "por defecto (conservador)"}
MARGEN_ESTIMACION = 1.2
# El simulador no factura: se apunta lo que habría costado con el coste
# medido en Heron (≈1 s fijo + 0,36 ms por medición).
SIM_FIJO_S, SIM_POR_MEDICION_S = 1.0, 0.00036


def segundos_a_eur(s: float) -> float:
    return s * USD_POR_SEGUNDO / EUR_A_USD


class Presupuesto:
    """Registro de lo gastado (segundos facturados por IBM) y del modelo de
    coste. Se niega a autorizar un trabajo si lo gastado más la estimación
    supera el tope."""

    def __init__(self, simulador: bool):
        self.ruta = AQUI / ("gasto_simulador.json" if simulador else "gasto.json")
        if self.ruta.exists():
            self.d = json.loads(self.ruta.read_text())
        else:
            self.d = {"tope_segundos": TOPE_SEGUNDOS, "tope_eur": TOPE_EUR, "modelo_coste": dict(COSTE_POR_DEFECTO),
                      "gastado_segundos": 0.0, "trabajos": []}

    @property
    def gastado(self) -> float:
        return float(self.d["gastado_segundos"])

    @property
    def restante(self) -> float:
        return self.d["tope_segundos"] - self.gastado

    def estimar(self, mediciones: list[int]) -> float:
        m = self.d["modelo_coste"]
        return (m["fijo_por_trabajo_s"] + sum(mediciones) * m["por_medicion_s"]) * MARGEN_ESTIMACION

    def autorizar(self, fase: str, mediciones: list[int]) -> float:
        est = self.estimar(mediciones)
        print(f"[presupuesto] {fase}: estimado {est:.1f} s (~{segundos_a_eur(est):.0f} €); "
              f"gastado {self.gastado:.1f} s (~{segundos_a_eur(self.gastado):.0f} €); "
              f"tope {self.d['tope_segundos']:.0f} s (~{segundos_a_eur(self.d['tope_segundos']):.0f} €)", flush=True)
        if self.gastado + est > self.d["tope_segundos"]:
            raise SystemExit(f"[presupuesto] NO se envía {fase}: superaría el tope "
                             f"({self.gastado:.1f} + {est:.1f} > {self.d['tope_segundos']:.0f} s).")
        return est

    def registrar(self, fase: str, job_id, segundos: float, mediciones: int, estimado: float, uso: dict | None):
        self.d["gastado_segundos"] = round(self.gastado + segundos, 3)
        self.d["trabajos"].append({"fase": fase, "job_id": job_id, "segundos": segundos, "estimado": round(estimado, 2),
                                   "mediciones": mediciones, "uso": uso, "fecha": ahora()})
        self.guardar()

    def recalibrar(self, puntos: list[tuple[float, int]]):
        """Tras la fase 1 (dos trabajos de tamaño distinto): ajusta
        segundos = fijo + mediciones × por_medición, con cotas conservadoras
        porque IBM factura segundos enteros."""
        (s1, m1), (s2, m2) = sorted(puntos, key=lambda p: p[1])[:2]
        # IBM factura segundos enteros (redondeo hacia arriba): la diferencia
        # real entre los dos trabajos es como mucho (s2 - s1 + 1). Se toma esa
        # cota superior por medición y el trabajo pequeño como fijo.
        por_med = (s2 - s1 + 1) / (m2 - m1) if m2 != m1 else max(s1 / m1, s2 / m2)
        fijo = s1
        self.d["modelo_coste"] = {"fijo_por_trabajo_s": round(fijo, 4), "por_medicion_s": por_med,
                                  "origen": f"medido en fase 1: {puntos} (segundos, mediciones)"}
        self.guardar()

    def guardar(self):
        self.ruta.write_text(json.dumps(self.d, indent=1, ensure_ascii=False, default=str))


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------ backend
def backend_real(nombre: str | None):
    """Backend Nighthawk de la cuenta guardada. Sin nombre, el primero cuya
    familia de procesador sea Nighthawk."""
    from qiskit_ibm_runtime import QiskitRuntimeService
    service = QiskitRuntimeService()
    if nombre:
        return service.backend(nombre)
    for b in service.backends(operational=True):
        if "nighthawk" in str(getattr(b, "processor_type", "")).lower():
            return b
    raise SystemExit("La cuenta no ve ningún backend de la familia Nighthawk. "
                     "Usa `prueba.py inspeccionar` para ver cuáles ve.")


def backend_falso():
    import warnings
    from qiskit_ibm_runtime.fake_provider import FakeNighthawk
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return FakeNighthawk()


def familia(b) -> str:
    return str(getattr(b, "processor_type", "") or b.name)


# ------------------------------------------------------------------ zona del chip
def puerta_2q(target) -> str:
    for g in ("cz", "ecr", "cx"):
        if g in target.operation_names:
            return g
    raise ValueError("El backend no tiene puerta de dos qubits conocida.")


def errores(backend) -> tuple[str, dict, dict]:
    t = backend.target
    g = puerta_2q(t)
    e2 = {}
    for qargs, p in t[g].items():
        if p is not None and p.error is not None:
            a, b = sorted(qargs)
            e2[(a, b)] = min(e2.get((a, b), 1.0), p.error)
    ro = {}
    for q in range(t.num_qubits):
        p = t["measure"].get((q,))
        if p is not None and p.error is not None:
            ro[q] = p.error
    return g, e2, ro


# Acoplador que no se usa: roto o muy malo. En hardware real casi nunca hay
# una zona grande sin defectos (el Sycamore de Google tenía un qubit muerto).
ERROR_OMITIR = 0.03
MAX_OMITIDAS = 4
# Cada acoplador omitido penaliza como si tuviera un 5 % de error: así no se
# prefieren zonas con huecos solo porque tienen menos puertas.
PENALIZACION_OMITIDA = (DEPTH / 4) * math.log(1 - 0.05)


def aristas_rejilla(filas: int, cols: int) -> list[tuple[int, int]]:
    out = []
    for r in range(filas):
        for c in range(cols):
            if c + 1 < cols:
                out.append((r * cols + c, r * cols + c + 1))
            if r + 1 < filas:
                out.append((r * cols + c, (r + 1) * cols + c))
    return out


def elegir_zona(backend, filas: int, cols: int, max_candidatas: int = 5000,
                max_omitidas: int = MAX_OMITIDAS, max_aislados: int = 0) -> dict:
    """La zona filas×cols del chip con mayor fidelidad prevista.

    Busca incrustaciones de la rejilla en el acoplamiento físico (VF2). Los
    acopladores con error ≥ ERROR_OMITIR no se usan (como mucho
    `max_omitidas`, y cada qubit conserva al menos 1 enlace bueno). Se
    descartan las zonas con una lectura inservible (≥ 25 %). Fidelidad
    prevista: cada arista se usa ~depth/4 veces y cada qubit se lee una vez.
    `max_aislados` admite qubits sin ningún enlace bueno (solo reciben
    puertas de un qubit): sirve para medir el error cuando un qubit muerto
    cae en el centro del chip, no para circuitos difíciles de simular."""
    import rustworkx as rx
    g, e2, ro = errores(backend)
    chip = rx.PyGraph()
    chip.add_nodes_from(range(backend.target.num_qubits))
    chip.add_edges_from_no_data(list(e2))
    log_aristas = aristas_rejilla(filas, cols)
    rej = rx.PyGraph()
    rej.add_nodes_from(range(filas * cols))
    rej.add_edges_from_no_data(log_aristas)
    mejor = None
    vistas = 0
    for mapa in rx.vf2_mapping(chip, rej, subgraph=True, induced=False, id_order=False):
        vistas += 1
        if vistas > max_candidatas:
            break
        fis = [None] * (filas * cols)
        for q_chip, q_rej in mapa.items():
            fis[q_rej] = q_chip
        lect = [ro.get(q, 1.0) for q in fis]
        if max(lect) >= 0.25:
            continue
        usadas, omitidas = [], []
        for la, lb in log_aristas:
            e = e2.get(tuple(sorted((fis[la], fis[lb]))), 1.0)
            (omitidas if e >= ERROR_OMITIR else usadas).append(((la, lb), e))
        if len(omitidas) > max_omitidas:
            continue
        grado = [0] * (filas * cols)
        for (la, lb), _ in usadas:
            grado[la] += 1
            grado[lb] += 1
        if sum(1 for x in grado if x < 1) > max_aislados:   # todo qubit entrelazado con al menos un vecino
            continue
        errs = [e for _, e in usadas]
        log_f = ((DEPTH / 4) * sum(math.log(1 - e) for e in errs) + sum(math.log(1 - e) for e in lect)
                 + PENALIZACION_OMITIDA * len(omitidas))
        if mejor is None or log_f > mejor["log_fidelidad_prevista"]:
            mejor = {"log_fidelidad_prevista": log_f, "fisicos": fis,
                     "aristas_omitidas": [list(x) for x, _ in omitidas],
                     "error_omitidas": [round(e, 3) for _, e in omitidas],
                     "error_2q_medio": float(np.mean(errs)), "error_2q_max": float(max(errs)),
                     "lectura_media": float(np.mean(lect)), "lectura_max": float(max(lect)),
                     "aislados": [i for i, x in enumerate(grado) if x < 1]}
    if mejor is None:
        raise SystemExit(f"No hay ninguna zona {filas}×{cols} en rejilla en {backend.name} con como mucho "
                         f"{max_omitidas} acopladores omitidos.")
    mejor.update({"puerta_2q": g, "candidatas_vistas": min(vistas, max_candidatas)})
    return mejor


# ------------------------------------------------------------------ circuitos
def circuito(filas: int, cols: int, depth: int, semilla: int, omitidas=()) -> QuantumCircuit:
    """El circuito en rejilla de spoofing_cost (`grid_circuit`: rotación
    aleatoria en cada qubit + CNOT en 4 patrones; qubit lógico r·cols + c),
    sin las CNOT de los acopladores omitidos. Sin omisiones es idéntico a
    `grid_circuit` (las omisiones no tocan el generador aleatorio)."""
    if not omitidas:
        return grid_circuit(filas, cols, depth, seed=semilla)
    quitar = {tuple(sorted(e)) for e in omitidas}
    rng = np.random.default_rng(semilla)
    n = filas * cols
    qc = QuantumCircuit(n, n)

    def cx(a, b):
        if tuple(sorted((a, b))) not in quitar:
            qc.cx(a, b)

    for layer in range(depth):
        for q in range(n):
            getattr(qc, rng.choice(("rx", "ry", "rz")))(float(rng.uniform(0, 2 * np.pi)), q)
        pattern = layer % 4
        if pattern < 2:
            for r in range(filas):
                for c in range(pattern, cols - 1, 2):
                    cx(r * cols + c, r * cols + c + 1)
        else:
            for c in range(cols):
                for r in range(pattern - 2, filas - 1, 2):
                    cx(r * cols + c, (r + 1) * cols + c)
    qc.measure(range(n), range(n))
    return qc


def puertas_2q(qc) -> int:
    return sum(1 for i in qc.data if i.operation.num_qubits == 2)


def transpilar(qc, backend, fisicos: list[int]):
    """Transpila con la disposición fija. Si el transpilador tuviera que
    meter SWAP (más puertas de dos qubits que las lógicas), aborta: el
    punto de Nighthawk es que no hagan falta."""
    tq = transpile(qc, backend=backend, initial_layout=fisicos, optimization_level=1, seed_transpiler=1)
    n_log, n_tr = puertas_2q(qc), puertas_2q(tq)
    if n_tr != n_log:
        raise SystemExit(f"El circuito transpilado tiene {n_tr} puertas de dos qubits y el lógico {n_log}: "
                         "la zona no es nativa (SWAP) o se han cancelado puertas. No se envía.")
    return tq, n_log


# ------------------------------------------------------------------ ejecución
def ejecutar(runner, circuitos: list, mediciones: list[int], limite_s: float | None):
    """Un solo trabajo de SamplerV2. `limite_s` = max_execution_time de IBM:
    si el trabajo se pasa de ese tiempo de QPU, IBM lo cancela."""
    from qiskit_ibm_runtime import SamplerV2
    sampler = SamplerV2(mode=runner)
    if limite_s is not None:
        sampler.options.max_execution_time = max(2, int(math.ceil(limite_s)))
    pubs = [(c, None, s) for c, s in zip(circuitos, mediciones)]
    t0 = time.time()
    job = sampler.run(pubs)
    t_envio = time.time()
    res = job.result()
    t_fin = time.time()
    job_id = job.job_id() if hasattr(job, "job_id") else None
    metricas = None
    try:
        metricas = job.metrics()
    except Exception:
        pass
    bits = [pub.data.c.get_bitstrings() for pub in res]
    return {"job_id": job_id, "bits": bits, "metricas": metricas,
            "t_envio_s": round(t_envio - t0, 3), "t_total_s": round(t_fin - t0, 3)}


def segundos_facturados(metricas) -> float | None:
    """Segundos de QPU que IBM factura, según las métricas del trabajo."""
    if not metricas:
        return None
    uso = metricas.get("usage") or {}
    for k in ("qpu_charge_time_seconds", "quantum_seconds", "seconds"):   # el primero es el que da IBM hoy
        if uso.get(k) is not None:
            return float(uso[k])
    return None
