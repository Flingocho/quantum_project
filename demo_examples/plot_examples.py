"""Figura de los ejemplos de ataque y defensa (results.json + images.pt).

    ./.venv/bin/python3 demo_examples/plot_examples.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import torch  # noqa: E402

DIR = Path(__file__).resolve().parent
SURFACE, INK, INK_2 = "#fcfcfb", "#0b0b0b", "#55534e"
MARK = {
    "defensa exitosa": "✓ defensa exitosa",
    "el ataque sobrevive a la defensa": "✗ el ataque sobrevive",
    "la defensa no recupera la identidad (gana una tercera)": "✗ gana una tercera identidad",
    "el ataque no engañó al modelo": "– el ataque no engañó",
}


def main() -> None:
    summary = json.loads((DIR / "results.json").read_text())
    images = torch.load(DIR / "images.pt")
    results = summary["results"]

    widths = [1, 1, 1, 0.22, 1, 1, 1, 0.22, 1, 1, 1]
    fig, axes = plt.subplots(3, 11, figsize=(13, 6.6), dpi=150,
                             gridspec_kw={"width_ratios": widths, "wspace": 0.06, "hspace": 0.55})
    fig.patch.set_facecolor(SURFACE)
    for ax in axes.flat:
        ax.set_facecolor(SURFACE)
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_visible(False)
    col_titles = ("original", "atacada", "copia ruidosa")
    for k, ((clean, attacked, noisy), r) in enumerate(zip(images, results)):
        row, block = divmod(k, 3)
        c0 = block * 4
        for j, img in enumerate((clean, attacked, noisy)):
            ax = axes[row, c0 + j]
            ax.imshow(img[0, 0].detach().numpy(), cmap="gray", vmin=0, vmax=1)
            if row == 0:
                ax.set_title(col_titles[j], fontsize=8.5, color=INK_2)
        ax_mid = axes[row, c0 + 1]
        ax_mid.text(
            0.5, -0.06,
            f"#{r['source_identity']} → finge #{r['target_identity']}\n"
            f"{MARK[r['outcome']]}  (votos {r['smoothing_votes']} para #{r['smoothing_winner']})",
            transform=ax_mid.transAxes, ha="center", va="top", fontsize=8.5, color=INK,
        )
    p = summary["params"]
    fig.suptitle(
        f"Ataque PGD (ε={str(p['epsilon']).replace('.', ',')}) y defensa con randomized smoothing "
        f"(σ={str(p['sigma']).replace('.', ',')}, "
        f"{p['num_samples']} copias), cada una con una semilla de hardware real auditada",
        fontsize=11, color=INK, x=0.01, ha="left",
    )
    fig.subplots_adjust(left=0.01, right=0.99, top=0.88, bottom=0.08)
    out = DIR / "examples.png"
    fig.savefig(out, facecolor=SURFACE)
    print(f"Figura en {out}")


if __name__ == "__main__":
    main()
