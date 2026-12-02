"""Prueba en IBM Nighthawk: XEB a 36/42/49 qubits, error por puerta,
cronómetro del reto y coste por circuito. Diseño en README.md.

Fases (en este orden):
    inspeccionar   gratis: backends visibles, zona de rejilla, sin SWAP, coste previsto
    calibrar       fase 1: 2 trabajos de 16 qubits (500 y 2×2000 mediciones) → coste real
    principal      fase 2: escalera 16/25 qubits + 36/42/49 qubits, un solo trabajo
    cronometro     fase 3: reto de drand → circuito → resultado, 5 veces
    rejilla8       extra: 8×8 (64 qubits) a prof. 16 → error efectivo a 64 qubits

    python spoofing_cost/nighthawk/prueba.py inspeccionar --simulador    # D6: primero aquí
    python spoofing_cost/nighthawk/prueba.py calibrar --simulador
    python spoofing_cost/nighthawk/prueba.py principal --simulador
    python spoofing_cost/nighthawk/prueba.py cronometro --simulador

En hardware real, sin --gastar solo enseña lo que haría y cuánto costaría.
No genera semillas ni escribe en Rekor.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import json
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from spoofing_cost.nighthawk import comun as C  # noqa: E402

# (filas, columnas, profundidad, circuitos, mediciones por circuito)
PLAN_REAL = {
    # Dos trabajos de tamaño distinto para separar el coste fijo del de
    # cada medición; el segundo da además datos de la escalera.
    "calibrar": [[(4, 4, 16, 1, 500)], [(4, 4, 16, 2, 2000)]],
    "principal": [(4, 4, 8, 2, 2000), (4, 4, 16, 2, 2000), (5, 5, 8, 2, 2000), (5, 5, 16, 2, 2000),
                  (6, 6, 16, 2, 2000), (6, 7, 16, 2, 2000), (7, 7, 16, 2, 2000)],
    "cronometro": [(7, 7, 16, 5, 1000)],
    # Mide el error a 64 qubits; prof. 16 aún se verifica en el portátil.
    # Muchas mediciones (baratas): la XEB prevista es ~0,03 y la precisión
    # la fija cuántas se verifiquen después.
    "rejilla8": [(8, 8, 16, 2, 10500)],
}
# En el simulador no se pueden muestrear 36-49 qubits con ruido: tamaños
# pequeños para ejecutar, y los reales solo se transpilan (sin SWAP, coste).
PLAN_SIM = {
    "calibrar": [[(3, 3, 16, 1, 500)], [(3, 3, 16, 2, 2000)]],
    "principal": [(3, 3, 8, 2, 2000), (3, 3, 16, 2, 2000), (4, 4, 8, 2, 2000), (4, 4, 16, 2, 2000),
                  (4, 5, 16, 2, 2000)],
    "cronometro": [(4, 5, 16, 2, 1000)],
    "rejilla8": [(4, 4, 16, 2, 2000)],
}
# En Nighthawk r2 (phoenix, chicago) cualquier 8×8 pasa por un qubit sin
# acopladores buenos: se deja aislado (solo puertas de un qubit).
ZONA_OPCIONES = {(8, 8): {"max_omitidas": 8, "max_aislados": 1}}


def preparar(args):
    if args.simulador:
        from qiskit_aer import AerSimulator
        backend = C.backend_falso()
        return backend, AerSimulator.from_backend(backend), "simulador", PLAN_SIM
    backend = C.backend_real(args.backend)
    return backend, backend, backend.name, PLAN_REAL


def construir(backend, plan, zonas: dict):
    circs, meta = [], []
    for filas, cols, depth, k, shots in plan:
        clave = (filas, cols)
        if clave not in zonas:
            zonas[clave] = C.elegir_zona(backend, filas, cols, **ZONA_OPCIONES.get(clave, {}))
        z = zonas[clave]
        for _ in range(k):
            semilla = secrets.randbits(32)          # circuito nuevo e imprevisible
            qc = C.circuito(filas, cols, depth, semilla, z["aristas_omitidas"])
            tq, g2 = C.transpilar(qc, backend, z["fisicos"])
            circs.append(tq)
            meta.append({"filas": filas, "cols": cols, "qubits": filas * cols, "depth": depth, "semilla": semilla,
                         "mediciones": shots, "puertas_2q": g2, "fisicos": z["fisicos"],
                         "aristas_omitidas": z["aristas_omitidas"], "aislados": z.get("aislados", []),
                         "error_2q_medio_calibracion": round(z["error_2q_medio"], 5),
                         "lectura_media_calibracion": round(z["lectura_media"], 5)})
    return circs, meta


def guardar(nombre: str, datos: dict) -> Path:
    ruta = C.AQUI / "resultados" / nombre
    ruta.parent.mkdir(exist_ok=True)
    ruta.write_text(json.dumps(datos, indent=1, ensure_ascii=False, default=str))
    print(f"guardado: {ruta.relative_to(C.ROOT)}")
    return ruta


def lanzar(args, fase: str, backend, runner, tag, circs, meta, pres: C.Presupuesto):
    shots = [m["mediciones"] for m in meta]
    est = pres.autorizar(fase, shots)
    if not args.simulador and not args.gastar:
        print(f"(simulacro) {len(circs)} circuitos, {sum(shots)} mediciones. Añade --gastar para enviarlo.")
        return None
    limite = None if args.simulador else min(est * 1.5, pres.restante)
    r = C.ejecutar(runner, circs, shots, limite)
    fact = C.segundos_facturados(r["metricas"])
    if args.simulador:
        fact = round(C.SIM_FIJO_S + sum(shots) * C.SIM_POR_MEDICION_S, 2)
    elif fact is None:
        fact = est
        print("AVISO: IBM no devolvió el uso; se apunta la estimación. Revisa la facturación.")
    pres.registrar(fase, r["job_id"], fact, sum(shots), est, (r["metricas"] or {}).get("usage"))
    print(f"[presupuesto] {fase}: facturado {fact} s (~{C.segundos_a_eur(fact):.1f} €). "
          f"Total {pres.gastado:.1f} s (~{C.segundos_a_eur(pres.gastado):.1f} €)")
    for m, b in zip(meta, r["bits"]):
        m["bits"] = b
    return r, fact


# ------------------------------------------------------------------ fases
def inspeccionar(args):
    if args.simulador:
        backend = C.backend_falso()
        print(f"Simulador: {backend.name}, {backend.num_qubits} qubits (topología de referencia de Nighthawk; "
              "errores no representativos según IBM)")
        plan = PLAN_REAL     # se comprueban los tamaños reales: transpilar no cuesta nada
    else:
        from qiskit_ibm_runtime import QiskitRuntimeService
        service = QiskitRuntimeService()
        print("Backends visibles para la cuenta:")
        for b in service.backends():
            st = b.status()
            print(f"  {b.name:18s} {b.num_qubits:4d} qubits  {C.familia(b):40s} "
                  f"operativo={st.operational} cola={st.pending_jobs}")
        backend = C.backend_real(args.backend)
        plan = PLAN_REAL
    zonas, resumen = {}, {"backend": backend.name, "familia": C.familia(backend), "fecha": C.ahora(), "zonas": {}}
    pres = C.Presupuesto(args.simulador)
    for fase in ("calibrar", "principal", "cronometro"):
        if fase == "calibrar":      # dos trabajos
            meta, est = [], 0.0
            for sub in plan[fase]:
                _, m = construir(backend, sub, zonas)
                meta += m
                est += pres.estimar([x["mediciones"] for x in m])
        else:
            circs, meta = construir(backend, plan[fase], zonas)
            if fase == "cronometro":    # un trabajo por repetición: el fijo se paga cada vez
                est = sum(pres.estimar([m["mediciones"]]) for m in meta)
            else:
                est = pres.estimar([m["mediciones"] for m in meta])
        resumen[fase] = {"circuitos": len(meta), "mediciones": sum(m["mediciones"] for m in meta),
                         "estimado_s": round(est, 1), "estimado_eur": round(C.segundos_a_eur(est), 1)}
    total = sum(resumen[f]["estimado_s"] for f in ("calibrar", "principal", "cronometro"))
    resumen["total_estimado_s"] = round(total, 1)
    resumen["total_estimado_eur"] = round(C.segundos_a_eur(total), 1)
    for (f, c), z in zonas.items():
        resumen["zonas"][f"{f}x{c}"] = {k: (round(v, 5) if isinstance(v, float) else v) for k, v in z.items()}
        print(f"zona {f}×{c}: fidelidad prevista {math.exp(z['log_fidelidad_prevista']):.3f}, "
              f"omitidos {len(z['aristas_omitidas'])} {z['error_omitidas']}, error 2q medio {z['error_2q_medio']:.4f} (máx {z['error_2q_max']:.4f}), "
              f"lectura {z['lectura_media']:.4f} (máx {z['lectura_max']:.3f}), {z['candidatas_vistas']} candidatas")
    print("sin SWAP en ningún tamaño (puertas transpiladas = lógicas)")
    for f in ("calibrar", "principal", "cronometro"):
        print(f"{f:11s}: {resumen[f]['circuitos']:2d} circuitos, {resumen[f]['mediciones']:6d} mediciones, "
              f"estimado {resumen[f]['estimado_s']:5.1f} s (~{resumen[f]['estimado_eur']:.0f} €)")
    print(f"TOTAL estimado (modelo actual): {total:.1f} s (~{C.segundos_a_eur(total):.0f} €); "
          f"tope del script {C.TOPE_SEGUNDOS:.0f} s (~{C.segundos_a_eur(C.TOPE_SEGUNDOS):.0f} €)")
    guardar(f"inspeccion_{'simulador' if args.simulador else backend.name}.json", resumen)


def calibrar(args):
    backend, runner, tag, plan = preparar(args)
    pres = C.Presupuesto(args.simulador)
    zonas, puntos, trabajos = {}, [], []
    for i, sub in enumerate(plan["calibrar"]):
        circs, meta = construir(backend, sub, zonas)
        out = lanzar(args, f"calibrar {i + 1}/{len(plan['calibrar'])}", backend, runner, tag, circs, meta, pres)
        if out is None:
            return
        r, fact = out
        puntos.append((fact, sum(m["mediciones"] for m in meta)))
        trabajos.append({"job_id": r["job_id"], "facturado_s": fact, "metricas": r["metricas"],
                         "t_total_s": r["t_total_s"], "circuitos": meta})
    pres.recalibrar(puntos)
    print(f"modelo de coste actualizado: {pres.d['modelo_coste']}")
    guardar(f"calibrar_{tag}.json", {"fase": "calibrar", "backend": tag, "familia": C.familia(backend),
                                     "fecha": C.ahora(), "modelo_coste": pres.d["modelo_coste"], "trabajos": trabajos})


def principal(args):
    backend, runner, tag, plan = preparar(args)
    pres = C.Presupuesto(args.simulador)
    if not args.simulador and not any(t["fase"].startswith("calibrar") for t in pres.d["trabajos"]):
        raise SystemExit("Primero la fase 1 (calibrar): fija el coste real por medición.")
    circs, meta = construir(backend, plan["principal"], {})
    out = lanzar(args, "principal", backend, runner, tag, circs, meta, pres)
    if out is None:
        return
    r, fact = out
    guardar(f"principal_{tag}.json", {"fase": "principal", "backend": tag, "familia": C.familia(backend), "fecha": C.ahora(),
                                      "job_id": r["job_id"], "facturado_s": fact, "metricas": r["metricas"],
                                      "t_total_s": r["t_total_s"], "circuitos": meta})


def rejilla8(args):
    backend, runner, tag, plan = preparar(args)
    if args.simulador:      # el 8×8 real no se puede muestrear con ruido: solo se transpila
        construir(backend, PLAN_REAL["rejilla8"], {})
        print("8×8 real: zona encontrada y sin SWAP en", backend.name)
    pres = C.Presupuesto(args.simulador)
    circs, meta = construir(backend, plan["rejilla8"], {})
    m0 = meta[0]
    print(f"zona {m0['filas']}×{m0['cols']}: {m0['puertas_2q']} puertas 2q, omitidos {len(m0['aristas_omitidas'])}, "
          f"aislados {m0['aislados']}, error 2q medio {m0['error_2q_medio_calibracion']}, lectura {m0['lectura_media_calibracion']}")
    out = lanzar(args, "rejilla8", backend, runner, tag, circs, meta, pres)
    if out is None:
        return
    r, fact = out
    guardar(f"rejilla8_{tag}.json", {"fase": "rejilla8", "backend": tag, "familia": C.familia(backend), "fecha": C.ahora(),
                                     "job_id": r["job_id"], "facturado_s": fact, "metricas": r["metricas"],
                                     "t_total_s": r["t_total_s"], "circuitos": meta})


def cronometro(args):
    """El reto es una ronda de drand: el circuito no existe hasta que se
    publica. Mide cuánto tarda el resultado desde ese momento."""
    from seed_management.drand_beacon import first_round_after, round_time, wait_for_drand_round
    backend, runner, tag, plan = preparar(args)
    pres = C.Presupuesto(args.simulador)
    filas, cols, depth, reps, shots = plan["cronometro"][0]
    reps = args.repeticiones or reps
    z = C.elegir_zona(backend, filas, cols)
    filas_out = []
    for i in range(reps):
        try:
            pres.autorizar(f"cronometro {i + 1}/{reps}", [shots])
        except SystemExit as e:
            print(e, "Se para el cronómetro aquí.")
            break
        if not args.simulador and not args.gastar:
            print("(simulacro) añade --gastar para enviarlo.")
            return
        ronda = first_round_after(datetime.now(timezone.utc), margin_seconds=0)
        d = wait_for_drand_round(ronda)
        t_obtenida = time.time()
        t_programada = round_time(ronda).timestamp()
        semilla = int.from_bytes(hashlib.sha256(bytes.fromhex(d.randomness_hex) + b"nighthawk-cronometro").digest()[:4], "big")
        qc = C.circuito(filas, cols, depth, semilla, z["aristas_omitidas"])
        tq, g2 = C.transpilar(qc, backend, z["fisicos"])
        t_circuito = time.time()
        est = pres.estimar([shots])
        r = C.ejecutar(runner, [tq], [shots], None if args.simulador else min(est * 1.5, pres.restante))
        t_resultado = time.time()
        fact = C.segundos_facturados(r["metricas"])
        if args.simulador:
            fact = round(C.SIM_FIJO_S + shots * C.SIM_POR_MEDICION_S, 2)
        elif fact is None:
            fact = est
        pres.registrar("cronometro", r["job_id"], fact, shots, est, (r["metricas"] or {}).get("usage"))
        fila = {"repeticion": i + 1, "ronda_drand": ronda, "semilla": semilla, "filas": filas, "cols": cols,
                "qubits": filas * cols, "depth": depth, "mediciones": shots, "puertas_2q": g2, "fisicos": z["fisicos"],
                "aristas_omitidas": z["aristas_omitidas"], "job_id": r["job_id"], "facturado_s": fact,
                "s_desde_reto": {"obtener_drand": round(t_obtenida - t_programada, 3),
                                 "circuito_listo": round(t_circuito - t_programada, 3),
                                 "resultado": round(t_resultado - t_programada, 3)},
                "s_trabajo": {"envio": r["t_envio_s"], "total": r["t_total_s"]},
                "timestamps_ibm": (r["metricas"] or {}).get("timestamps"), "bits": r["bits"][0]}
        filas_out.append(fila)
        print(f"rep {i + 1}: resultado a {fila['s_desde_reto']['resultado']:.1f} s del reto "
              f"(circuito listo a {fila['s_desde_reto']['circuito_listo']:.1f} s), facturado {fact} s", flush=True)
    if filas_out:
        guardar(f"cronometro_{tag}.json", {"fase": "cronometro", "backend": tag, "familia": C.familia(backend),
                                           "fecha": C.ahora(), "repeticiones": filas_out})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fase", choices=["inspeccionar", "calibrar", "principal", "cronometro", "rejilla8"])
    ap.add_argument("--simulador", action="store_true", help="FakeNighthawk + AerSimulator (D6)")
    ap.add_argument("--backend", default=None, help="nombre del backend Nighthawk (por defecto, el primero que se vea)")
    ap.add_argument("--gastar", action="store_true", help="enviar de verdad a IBM (gasta cuota)")
    ap.add_argument("--repeticiones", type=int, default=None, help="cronómetro: nº de repeticiones")
    args = ap.parse_args()
    {"inspeccionar": inspeccionar, "calibrar": calibrar, "principal": principal, "cronometro": cronometro,
     "rejilla8": rejilla8}[args.fase](args)


if __name__ == "__main__":
    main()
