"""Conclusiones de la prueba en Nighthawk, con los criterios fijados ANTES
de medir (README.md):

- Piloto de 49 qubits viable si: XEB a 49 qubits ≥ 0,05 con ≥ 3σ, mediana
  del cronómetro ≤ 30 s y verificación de una semilla en ≤ 10 h de GPU.
- Si a 49 no llega a 3σ pero a 42 sí: el tamaño del piloto es 42 qubits.
- Si el error efectivo por puerta es peor que en Heron (0,64 %), Nighthawk
  no aporta todavía.

    python spoofing_cost/nighthawk/analizar.py <backend>        # o: simulador
"""
from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from spoofing_cost.nighthawk import comun as C  # noqa: E402

RES = C.AQUI / "resultados"
ERROR_HERON = 0.0064          # spoofing_cost/xeb_native, ibm_marrakesh, 1 dic 2026
CRITERIO = {"xeb_min": 0.05, "sigmas": 3.0, "crono_mediana_s": 30.0, "verificacion_h": 10.0}


def cargar(nombre: str):
    r = RES / nombre
    return json.loads(r.read_text()) if r.exists() else None


def combinar(filas: list[dict]) -> dict:
    """Media ponderada por inversa de la varianza de varios circuitos."""
    w = np.array([1 / max(f["sigma"], 1e-9) ** 2 for f in filas])
    x = np.array([f["xeb"] for f in filas])
    m = float((w * x).sum() / w.sum())
    s = float(1 / math.sqrt(w.sum()))
    return {"xeb": m, "sigma": s, "sigmas": m / s if s > 0 else None, "circuitos": len(filas),
            "muestras": sum(f["muestras"] for f in filas)}


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "simulador"
    ver = []
    for fase in ("calibrar", "principal"):
        v = cargar(f"verificacion_{fase}_{tag}.json")
        if v:
            ver += v["circuitos"]
    if not ver:
        raise SystemExit(f"No hay verificaciones para {tag}: ejecuta antes verificar.py.")

    # 1. Error efectivo por puerta (escalera, vector de estado): ln F = n·a + G·b
    esc = [f for f in ver if f["metodo"] == "vector de estado" and f["xeb"] > 0.01]
    ajuste = None
    if len({(f["qubits"], f["puertas_2q"]) for f in esc}) >= 2:
        A = np.array([[f["qubits"], f["puertas_2q"]] for f in esc], float)
        y = np.array([math.log(f["xeb"]) for f in esc])
        (a, b), *_ = np.linalg.lstsq(A, y, rcond=None)
        modo = "libre"
        if a > 0:   # lectura "negativa": sin sentido físico; se fija la de la calibración
            ro = [f["lectura_media_calibracion"] for f in esc if f.get("lectura_media_calibracion") is not None]
            a = math.log(1 - (statistics.mean(ro) if ro else 0.0))
            r = y - a * A[:, 0]
            b = float((A[:, 1] * r).sum() / (A[:, 1] ** 2).sum())
            modo = "lectura fijada a la calibración"
        ajuste = {"error_lectura_efectivo": 1 - math.exp(a), "error_por_puerta_efectivo": 1 - math.exp(b),
                  "puntos": len(esc), "modo": modo}

    def predecir(n, g2):
        if not ajuste:
            return None
        return (1 - ajuste["error_lectura_efectivo"]) ** n * (1 - ajuste["error_por_puerta_efectivo"]) ** g2

    # 2. XEB por tamaño
    por_tam = {}
    for f in ver:
        por_tam.setdefault((f["qubits"], f["depth"]), []).append(f)
    tabla = []
    for (n, d), filas in sorted(por_tam.items()):
        c = combinar(filas)
        g2 = filas[0]["puertas_2q"]
        c.update({"qubits": n, "depth": d, "puertas_2q": g2, "metodo": filas[0]["metodo"],
                  "xeb_predicho_por_ajuste": predecir(n, g2)})
        s_amp = [f.get("s_por_amplitud") for f in filas if f.get("s_por_amplitud")]
        if s_amp and c["xeb"] > 0:
            s = statistics.median(s_amp)
            amps = (5 / c["xeb"]) ** 2
            c.update({"s_por_amplitud": s, "amplitudes_5_sigma": round(amps),
                      "horas_verificar_semilla": amps * s / 3600})
        tabla.append(c)

    # 3. Cronómetro
    crono = cargar(f"cronometro_{tag}.json")
    crono_res = None
    if crono:
        t = [r["s_desde_reto"]["resultado"] for r in crono["repeticiones"]]
        crono_res = {"repeticiones": len(t), "mediana_s": statistics.median(t), "min_s": min(t), "max_s": max(t),
                     "circuito_listo_mediana_s": statistics.median(r["s_desde_reto"]["circuito_listo"]
                                                                   for r in crono["repeticiones"])}

    # 4. Coste
    gasto = C.Presupuesto(tag == "simulador").d
    coste = {"segundos": gasto["gastado_segundos"], "eur": round(C.segundos_a_eur(gasto["gastado_segundos"]), 2),
             "modelo": gasto["modelo_coste"]}
    m = gasto["modelo_coste"]
    coste["eur_por_circuito_2000_mediciones"] = round(C.segundos_a_eur(m["por_medicion_s"] * 2000), 3)

    # 5. Decisión con los criterios fijados de antemano
    def fila(n):
        return next((x for x in tabla if x["qubits"] == n and x["depth"] == 16), None)

    def pasa(x):
        return bool(x and x["xeb"] >= CRITERIO["xeb_min"] and (x["sigmas"] or 0) >= CRITERIO["sigmas"])

    f49, f42 = fila(49), fila(42)
    crono_ok = bool(crono_res and crono_res["mediana_s"] <= CRITERIO["crono_mediana_s"])
    verif_ok = bool(f49 and f49.get("horas_verificar_semilla") is not None
                    and f49["horas_verificar_semilla"] <= CRITERIO["verificacion_h"])
    if ajuste and ajuste["error_por_puerta_efectivo"] > ERROR_HERON:
        decision = "Nighthawk no aporta todavía: su error efectivo por puerta es peor que el de Heron."
    elif pasa(f49) and crono_ok and verif_ok:
        decision = "Piloto de 49 qubits viable."
    elif pasa(f49) or pasa(f42):
        motivos = []
        if not pasa(f49):
            motivos.append("XEB a 49 sin significación")
        if not crono_ok:
            motivos.append("cronómetro por encima de 30 s o sin medir")
        if not verif_ok:
            motivos.append("verificación a 49 por encima de 10 h o sin medir")
        decision = ("Piloto a 42 qubits" if not pasa(f49) else "Piloto de 49 qubits con reservas") + \
                   f" ({'; '.join(motivos)})."
    elif f49 is None and f42 is None and tag != "simulador":
        decision = "Pendiente: falta verificar los circuitos de 36-49 qubits (red tensorial)."
    elif tag == "simulador":
        decision = "Ensayo en simulador: los tamaños del piloto (36-49 qubits) no se ejecutan; no hay decisión."
    else:
        decision = "Sin señal significativa en los tamaños del piloto: no hay piloto con este hardware hoy."

    out = {"backend": tag, "fecha": C.ahora(), "criterios": CRITERIO, "error_heron": ERROR_HERON,
           "ajuste": ajuste, "por_tamano": tabla, "cronometro": crono_res, "coste": coste, "decision": decision}
    (RES / f"conclusiones_{tag}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))

    print(f"== Conclusiones ({tag})")
    if ajuste:
        print(f"error efectivo por puerta: {ajuste['error_por_puerta_efectivo'] * 100:.2f} % "
              f"(Heron {ERROR_HERON * 100:.2f} %), lectura {ajuste['error_lectura_efectivo'] * 100:.2f} %, "
              f"{ajuste['puntos']} puntos, {ajuste['modo']}")
    for x in tabla:
        pred = f", ajuste predice {x['xeb_predicho_por_ajuste']:.3f}" if x["xeb_predicho_por_ajuste"] else ""
        ver_h = f", verificar una semilla ~{x['horas_verificar_semilla']:.1f} h" if "horas_verificar_semilla" in x else ""
        print(f"  {x['qubits']:3d} q prof. {x['depth']:2d}: XEB {x['xeb']:.4f} ± {x['sigma']:.4f} "
              f"({x['sigmas']:.1f} σ, {x['muestras']} muestras, {x['metodo']}){pred}{ver_h}")
    if crono_res:
        print(f"cronómetro: mediana {crono_res['mediana_s']:.1f} s del reto al resultado "
              f"(mín {crono_res['min_s']:.1f}, máx {crono_res['max_s']:.1f}; {crono_res['repeticiones']} rep.)")
    print(f"coste: {coste['segundos']} s (~{coste['eur']} €); ~{coste['eur_por_circuito_2000_mediciones']} € "
          "por circuito de 2000 mediciones")
    print(f"DECISIÓN: {decision}")


if __name__ == "__main__":
    main()
