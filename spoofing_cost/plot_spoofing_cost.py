"""Gráfico de la curva de coste de falsificación, a partir de results.json
(lo genera spoofing_cost_curve.py). Se regenera sin volver a medir:

    ./.venv/bin/python3 spoofing_cost/plot_spoofing_cost.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

DIR = Path(__file__).resolve().parent

# Paleta de referencia (skill dataviz), validada: azul y naranja pasan
# CVD (ΔE 24,7) y contraste sobre la superficie clara. El color codifica
# el método; el trazo (continuo/discontinuo) la topología, para que la
# identidad no dependa solo del color.
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#55534e"
GRID = "#e4e2dc"
COLOR = {"statevector": "#2a78d6", "matrix_product_state": "#eb6834"}
DASH = {"1d": "-", "2d": "--", "2d_native": "-."}
MARKER = {"1d": "o", "2d": "s", "2d_native": "^"}
METHOD_LABEL = {"statevector": "vector de estado", "matrix_product_state": "MPS"}
TOPO_LABEL = {"1d": "cadena 1D (la actual)", "2d": "rejilla 2D",
              "2d_native": "rejilla 2D nativa, sin SWAP (estimación)"}


def _style(ax):
    ax.set_facecolor(SURFACE)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(INK_2)
    ax.tick_params(colors=INK_2, labelsize=9)


def main() -> None:
    r = json.loads((DIR / "results.json").read_text())
    window = r["window"]["median_s"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), dpi=160)
    fig.patch.set_facecolor(SURFACE)

    def es(x: float, nd: int = 1) -> str:
        return f"{x:.{nd}f}".replace(".", ",")

    ticks = [8, 16, 32, 64, 128]

    # --- Panel 1: tiempo de falsificar ------------------------------------
    _style(ax1)
    timeout = r["timeout_s"]
    for topo in ("1d", "2d"):
        for method in ("statevector", "matrix_product_state"):
            pts = [p for p in r["spoofing"] if p["topology"] == topo and p["method"] == method]
            ok = [p for p in pts if p["status"] == "ok"]
            if not ok:
                continue
            ax1.plot([p["qubits"] for p in ok], [p["seconds"] for p in ok], DASH[topo],
                     color=COLOR[method], linewidth=2, marker=MARKER[topo], markersize=6,
                     markeredgecolor=SURFACE, markeredgewidth=1.5,
                     label=f"{METHOD_LABEL[method]} · {TOPO_LABEL[topo]}")
            for p in pts:
                if p["status"] != "ok":
                    q = p["size"] if topo == "1d" else p["size"] ** 2
                    ax1.plot(q, timeout, marker="x", color=COLOR[method], markersize=9,
                             markeredgewidth=2.2, linestyle="none")
    ax1.plot([], [], marker="x", color=INK_2, linestyle="none", markersize=8, markeredgewidth=2,
             label=f"× no terminó en {timeout:.0f} s (límite de esta prueba)")
    ax1.axhline(timeout, color=GRID, linewidth=1.2)
    ax1.axhline(window, color=INK, linewidth=1.2, linestyle=":")
    ax1.text(8.4, window * 1.35,
             f"ventana del operador: {es(window)} s\n(latencia mediana real en IBM)",
             fontsize=8.5, color=INK, va="bottom")
    ax1.set_yscale("log")
    ax1.set_xscale("log", base=2)
    ax1.set_xticks(ticks, [str(t) for t in ticks])
    ax1.set_ylim(0.005, 2000)
    ax1.set_xlabel("qubits", color=INK_2, fontsize=10)
    ax1.set_ylabel(f"segundos para falsificar {r['shots']} muestras", color=INK_2, fontsize=10)
    ax1.set_title("Tiempo de falsificar en un portátil (profundidad 16)", color=INK,
                  fontsize=11.5, loc="left", pad=10)
    ax1.legend(fontsize=8, frameon=False, loc="lower right", labelcolor=INK, handlelength=3.2)

    # --- Panel 2: XEB esperado en hardware --------------------------------
    _style(ax2)
    for topo in ("1d", "2d", "2d_native"):
        pts = [p for p in r["hardware_model"] if p["topology"] == topo]
        ax2.plot([p["qubits"] for p in pts], [p["predicted_xeb"] for p in pts], DASH[topo],
                 color=INK_2, linewidth=2, marker=MARKER[topo], markersize=6,
                 markeredgecolor=SURFACE, markeredgewidth=1.5,
                 label=f"modelo · {TOPO_LABEL[topo]}")
    for i, m in enumerate(r["measured_on_hardware"]):
        ax2.plot(m["qubits"], m["xeb"], marker="D", color=COLOR["statevector"], markersize=8,
                 markeredgecolor=SURFACE, markeredgewidth=1.5, linestyle="none",
                 label="medido en ibm_marrakesh" if i == 0 else None)
        ax2.annotate(f"{m['qubits']}q, prof. {m['depth']}: {es(m['xeb'], 2)}",
                     xy=(m["qubits"], m["xeb"]), xytext=(8, -3), textcoords="offset points",
                     fontsize=8, color=INK_2)
    ax2.axhline(0.5, color=INK, linewidth=1.2, linestyle=":")
    ax2.text(140, 0.515, "umbral de aceptación del proyecto (0,5)", fontsize=8.5, color=INK, ha="right")
    floor = 3 / (r["shots"] ** 0.5)
    ax2.axhline(floor, color=INK_2, linewidth=1, linestyle=":")
    ax2.text(8.4, floor - 0.012, f"mín. detectable ≈{es(floor, 2)}",
             fontsize=8.5, color=INK_2, va="top")
    ax2.set_ylim(0, 1.02)
    ax2.set_xscale("log", base=2)
    ax2.set_xticks(ticks, [str(t) for t in ticks])
    ax2.set_xlabel("qubits", color=INK_2, fontsize=10)
    ax2.set_ylabel("XEB esperado (tasas de error de Heron)", color=INK_2, fontsize=10)
    ax2.set_title("Lo que daría el hardware (profundidad 16)", color=INK,
                  fontsize=11.5, loc="left", pad=10)
    ax2.legend(fontsize=8, frameon=False, loc="upper right", labelcolor=INK, handlelength=3.2)

    fig.tight_layout()
    out = DIR / "spoofing_cost_curve.png"
    fig.savefig(out, facecolor=SURFACE)
    print(f"Gráfico en {out}")


if __name__ == "__main__":
    main()
