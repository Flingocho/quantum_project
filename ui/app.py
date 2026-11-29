"""Interfaz visual del pipeline de randomness auditable.

Bloque 1 (RCS + XEB): genera un circuito, lo ejecuta y evalúa su calidad
de muestreo. Bloque 2 (DRBG + semillas): valida una semilla a partir
de un resultado del Bloque 1 y la expande en ruido. Se ejecuta con:

    streamlit run ui/app.py

desde la raíz del proyecto (con el venv activado).

Todo el trabajo de Qiskit ocurre en un subproceso aparte (ver
`rcs_xeb/cli_worker.py` y `rcs_xeb/runner.py`) — este archivo nunca
importa ni ejecuta código de Qiskit directamente, solo muestra los datos
planos (JSON + imagen) que el subproceso devuelve. `seed_management/` y
`dp_smoothing/` no usan Qiskit en absoluto (ver AGENTS.md), así que sí
se importan y se llaman directamente aquí, sin pasar por un subproceso.

Estructura: un resumen del pipeline completo, una pestaña (`st.tabs`)
por bloque de la tesis (RCS+XEB, DRBG/semillas, randomized smoothing) y
un Bloque 4 de conclusión, para que cada uno se navegue como una
sección independiente sin convertir la página en un scroll
interminable. Los controles del circuito viven en la barra lateral,
siempre visibles sea cual sea la pestaña activa, porque el resultado
del Bloque 1 alimenta a los otros vía `st.session_state`.
"""

from __future__ import annotations

import base64
import math
import secrets
import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rcs_xeb.runner import (  # noqa: E402
    run_bloch_isolated,
    run_circuit_image_isolated,
    run_depth_sweep_isolated,
    run_experiment_isolated,
)
from seed_management.drbg import HmacDrbg  # noqa: E402
from seed_management.inference_log import HashingDrbg, next_seed_in_order  # noqa: E402
from seed_management.extraction import (  # noqa: E402
    SeedExtractionError,
    extract_xeb_validated_seed,
)
from seed_management.store import (  # noqa: E402
    SeedAlreadyConsumedError,
    SeedStore,
)
from dp_smoothing.smoothing import certify_radius, randomized_smoothing_predict  # noqa: E402


@st.cache_data(show_spinner="Cargando el dataset de identidades...")
def _cached_faces_dataset() -> tuple:
    from dp_smoothing.dataset import load_all_faces

    return load_all_faces()


@st.cache_data(show_spinner=False)
def _cached_dataset_grid_png() -> bytes:
    import io

    from PIL import Image

    from dp_smoothing.dataset import build_identity_grid

    images, labels = _cached_faces_dataset()
    grid = build_identity_grid(images, labels)
    buf = io.BytesIO()
    Image.fromarray(grid).save(buf, format="PNG")
    return buf.getvalue()


@st.cache_data(show_spinner=False)
def _attack_vectors_diagram_png() -> bytes:
    """Diagrama del caso de uso: los dos vectores de ataque (manipular la
    fuente de ruido vs. perturbar la foto de entrada) y qué bloque del
    pipeline cierra cada uno. Generado con matplotlib (mismo mecanismo
    que `_diff_tensor_to_png`) en vez de con una imagen externa —
    ninguna imagen de terceros, nada que citar ni que pueda pesar en
    derechos de autor.
    """
    import io

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

    BG = "#0B0F19"
    NODE_FACE = "#141A29"
    PIPE_EDGE = "#6C5CE7"
    MUTED_EDGE = "#8B93A7"
    OUTCOME_EDGE = "#2ECC71"
    TEXT = "#E7E9F3"
    SUBTEXT = "#8B93A7"
    ATTACK = "#EF4444"
    FLOW_A = "#6C5CE7"
    FLOW_B = "#22D3EE"

    fig, ax = plt.subplots(figsize=(9.2, 6.4), dpi=170)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    ax.set_xlim(0, 10)
    ax.set_ylim(-0.4, 6.2)
    ax.axis("off")

    def node(xy, w, h, text, sub=None, edge=PIPE_EDGE, text_size=10.5):
        x, y = xy
        box = FancyBboxPatch(
            (x - w / 2, y - h / 2),
            w,
            h,
            boxstyle="round,pad=0.02,rounding_size=0.14",
            linewidth=1.8,
            edgecolor=edge,
            facecolor=NODE_FACE,
            zorder=3,
        )
        ax.add_patch(box)
        ty = y + (0.14 if sub else 0)
        ax.text(
            x, ty, text, ha="center", va="center", color=TEXT,
            fontsize=text_size, fontweight="bold", zorder=4,
        )
        if sub:
            ax.text(
                x, y - 0.28, sub, ha="center", va="center",
                color=SUBTEXT, fontsize=8.2, zorder=4,
            )
        return xy

    def arrow(p1, p2, color=FLOW_A, style="-", lw=1.8, curve=0.0):
        arr = FancyArrowPatch(
            p1, p2, arrowstyle="-|>", mutation_scale=15,
            color=color, linewidth=lw, linestyle=style,
            connectionstyle=f"arc3,rad={curve}", zorder=2,
            shrinkA=2, shrinkB=2,
        )
        ax.add_patch(arr)

    def edge_label(p1, p2, text, color, pos=0.5, dy=0.0):
        mx = p1[0] + (p2[0] - p1[0]) * pos
        my = p1[1] + (p2[1] - p1[1]) * pos + dy
        ax.text(
            mx, my, text, ha="center", va="center", color=color,
            fontsize=7.6, style="italic", zorder=5, linespacing=1.4,
            bbox=dict(boxstyle="round,pad=0.2", fc=BG, ec="none", alpha=0.92),
        )

    # -- Atacante, arriba en el centro -----------------------------------
    attacker = node((5, 5.6), 2.6, 0.7, "Atacante", edge=ATTACK)

    # -- Los dos objetivos que puede intentar atacar ----------------------
    src = node(
        (2.2, 4.15), 3.35, 0.9,
        "Fuente de ruido", "Bloques 1 + 2",
    )
    photo = node(
        (7.8, 4.15), 3.35, 0.9,
        "Foto de entrada", "identidad a validar",
        edge=MUTED_EDGE,
    )

    arrow((3.7, 5.28), (2.85, 4.62), color=ATTACK, style="--")
    edge_label(
        (3.7, 5.28), (2.85, 4.62),
        "vector 1\ndegradar o filtrar\nel ruido", ATTACK, dy=0.18,
    )
    arrow((6.3, 5.28), (7.15, 4.62), color=ATTACK, style="--")
    edge_label(
        (6.3, 5.28), (7.15, 4.62),
        "vector 2\nperturbación adversaria\n(PGD dirigido)", ATTACK, dy=0.18,
    )

    # -- Convergen en la defensa (Bloque 3) --------------------------------
    defense = node(
        (5, 2.3), 4.3, 1.0,
        "Bloque 3 — Randomized smoothing",
        "vota entre copias ruidosas del modelo",
    )

    arrow((2.2, 3.7), (4.0, 2.65), color=FLOW_A, curve=-0.12)
    edge_label((2.2, 3.7), (4.0, 2.65), "ruido auditable\n(XEB + HMAC_DRBG)", FLOW_A, pos=0.42, dy=0.3)

    arrow((7.8, 3.7), (6.0, 2.65), color=FLOW_B, curve=0.12)
    edge_label((7.8, 3.7), (6.0, 2.65), "foto potencialmente\ninfectada", FLOW_B, pos=0.42, dy=0.3)

    # -- Resultado ----------------------------------------------------------
    outcome = node(
        (5, 0.55), 4.6, 0.85,
        "Identidad correcta pese al ataque",
        edge=OUTCOME_EDGE, text_size=9.5,
    )
    arrow((5, 1.8), (5, 0.98), color=OUTCOME_EDGE, lw=2.0)

    # -- Leyenda --------------------------------------------------------
    legend_y = -0.25
    ax.plot([0.15, 0.65], [legend_y, legend_y], color=ATTACK, linestyle="--", linewidth=1.8)
    ax.text(0.8, legend_y, "vector de ataque", color=SUBTEXT, fontsize=7.6, va="center")
    ax.plot([3.1, 3.6], [legend_y, legend_y], color=FLOW_A, linewidth=1.8)
    ax.text(3.75, legend_y, "flujo de datos", color=SUBTEXT, fontsize=7.6, va="center")
    ax.plot([5.9, 6.4], [legend_y, legend_y], color=OUTCOME_EDGE, linewidth=1.8)
    ax.text(6.55, legend_y, "resultado", color=SUBTEXT, fontsize=7.6, va="center")

    fig.tight_layout(pad=0.4)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=BG)
    plt.close(fig)
    return buf.getvalue()


_INTRO_PALETTE = {
    "bg": "#0B0F19",
    "panel": "#141A29",
    "text": "#E7E9F3",
    "subtext": "#8B93A7",
    "good": "#2ECC71",
    "bad": "#EF4444",
    "accent_a": "#6C5CE7",
    "accent_b": "#22D3EE",
}


_ASSETS_DIR = Path(__file__).resolve().parent / "assets"


@st.cache_data(show_spinner=False)
def _b64_image(path: str) -> str:
    """Fotos ORIGINALES de cada paper (extraídas directamente de los PDFs
    oficiales, ver `assets/ATTRIBUTIONS.md` y D16 en docs/DECISIONS.md —
    excepción puntual y explícitamente autorizada a la norma general de
    "sin imágenes de terceros" del resto de la app), embebidas como
    data URI para animarlas con un crossfade CSS puro en la
    Introducción — ver `_crossfade_photo_html`."""
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


_INTRO_PHOTO_BOX_PX = 340  # aspect-ratio:1/1 -> la altura del marco es lo que más pesa en el alto del paso


def _framed_photo_html(path, border_color: str) -> str:
    return (
        f'<div style="max-width:{_INTRO_PHOTO_BOX_PX}px; margin:0 auto; aspect-ratio:1/1; '
        f'overflow:hidden; border-radius:14px; border:2px solid {border_color}; '
        f'box-shadow:0 0 22px {border_color}40;">'
        f'<img src="data:image/png;base64,{_b64_image(str(path))}" '
        'style="width:100%; height:100%; object-fit:cover; display:block;"></div>'
    )


def _crossfade_photo_html(before_path, after_path, before_color: str, after_color: str) -> str:
    """Superpone dos fotos en el mismo marco y anima la opacidad de la
    segunda de 0 a 1 al montarse en el DOM. Streamlit solo vuelve a
    renderizar este bloque cuando cambia `st.session_state` tras el
    clic de "revelar", así que el disparo de la animación @keyframes
    coincide exactamente con ese momento — no hace falta JS ni un
    listener explícito."""
    return (
        f'<div style="position:relative; max-width:{_INTRO_PHOTO_BOX_PX}px; margin:0 auto; '
        'aspect-ratio:1/1;">'
        f'<img src="data:image/png;base64,{_b64_image(str(before_path))}" style="position:absolute; '
        f'inset:0; width:100%; height:100%; object-fit:cover; border-radius:14px; '
        f'border:2px solid {before_color};">'
        f'<img src="data:image/png;base64,{_b64_image(str(after_path))}" style="position:absolute; '
        f'inset:0; width:100%; height:100%; object-fit:cover; border-radius:14px; '
        f'border:2px solid {after_color}; opacity:0; '
        'animation: intro-crossfade 1.4s ease forwards; animation-delay:0.2s; '
        f'box-shadow:0 0 26px {after_color}66;">'
        '</div>'
        '<style>@keyframes intro-crossfade { to { opacity: 1; } }</style>'
    )


def _draw_face_icon(ax, cx, cy, r, attacked, p):
    """Rostro genérico (círculo + ojos + boca) — nunca una foto real de
    ninguna persona, ver el aviso de la pestaña sobre el caso de Sharif et
    al. `attacked=True` superpone unas "gafas" rayadas que evocan el
    patrón adversario impreso, sin reproducirlo."""
    from matplotlib.patches import Circle, Rectangle

    face = Circle((cx, cy), r, facecolor="#2A3350", edgecolor=p["subtext"], linewidth=1.4, zorder=3)
    ax.add_patch(face)
    eye_l = Circle((cx - r * 0.35, cy + r * 0.15), r * 0.09, facecolor=p["text"], zorder=4)
    eye_r = Circle((cx + r * 0.35, cy + r * 0.15), r * 0.09, facecolor=p["text"], zorder=4)
    ax.add_patch(eye_l)
    ax.add_patch(eye_r)
    mouth = Rectangle((cx - r * 0.25, cy - r * 0.35), r * 0.5, r * 0.06, facecolor=p["text"], zorder=4)
    ax.add_patch(mouth)
    if attacked:
        glasses = Rectangle(
            (cx - r * 0.55, cy + r * 0.02), r * 1.1, r * 0.28,
            facecolor=p["accent_a"], edgecolor=p["bad"], linewidth=1.4,
            alpha=0.9, hatch="//", zorder=5,
        )
        ax.add_patch(glasses)


@st.cache_data(show_spinner=False)
def _smoothing_vote_diagram_png() -> bytes:
    """El mecanismo de randomized smoothing en una imagen: N copias
    ruidosas de la misma foto atacada, cada una vota, gana la mayoría."""
    import io

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

    p = _INTRO_PALETTE
    fig, ax = plt.subplots(figsize=(10.6, 5.1), dpi=170)
    fig.patch.set_facecolor(p["bg"])
    ax.set_facecolor(p["bg"])
    ax.set_xlim(0, 11.0)
    ax.set_ylim(0, 5.2)
    ax.axis("off")

    src = FancyBboxPatch(
        (0.2, 2.15), 1.55, 1.6, boxstyle="round,pad=0.02,rounding_size=0.12",
        linewidth=1.8, edgecolor=p["bad"], facecolor=p["panel"], zorder=2,
    )
    ax.add_patch(src)
    _draw_face_icon(ax, 0.97, 2.98, 0.58, True, p)
    ax.text(0.97, 2.35, "foto atacada", ha="center", va="center", color=p["subtext"], fontsize=7.6)

    ax.add_patch(FancyArrowPatch(
        (1.85, 2.95), (2.55, 2.95), arrowstyle="-|>", mutation_scale=15,
        color=p["accent_a"], linewidth=2.0, zorder=3,
    ))
    ax.text(2.2, 3.65, "+ ruido\nauditable\n(× N copias)", ha="center", va="center",
            color=p["accent_a"], fontsize=7.4, style="italic", linespacing=1.3)

    votes = [True, True, True, True, False]
    xs = np.linspace(3.05, 7.85, len(votes))
    rng = np.random.default_rng(3)
    for x, good in zip(xs, votes):
        accent = p["good"] if good else p["bad"]
        box = FancyBboxPatch(
            (x - 0.5, 2.35), 1.0, 1.35, boxstyle="round,pad=0.02,rounding_size=0.1",
            linewidth=1.3, edgecolor=accent, facecolor=p["panel"], zorder=2,
        )
        ax.add_patch(box)
        _draw_face_icon(ax, x, 3.28, 0.36, False, p)
        dots_x = x + (rng.random(16) - 0.5) * 0.9
        dots_y = 3.28 + (rng.random(16) - 0.5) * 0.9
        ax.scatter(dots_x, dots_y, s=0.9, color=p["accent_b"], alpha=0.45, zorder=4)
        ax.text(x, 2.55, "✓ correcta" if good else "✗ otra", ha="center", va="center",
                color=accent, fontsize=6.6, family="monospace", zorder=5, fontweight="bold")

    ax.text(5.5, 4.35, "N muestras independientes, cada una con una realización de ruido distinta",
            ha="center", va="center", color=p["subtext"], fontsize=8.2, style="italic")

    ax.add_patch(FancyArrowPatch(
        (8.05, 3.0), (8.75, 3.0), arrowstyle="-|>", mutation_scale=16,
        color=p["good"], linewidth=2.2, zorder=3,
    ))

    outcome = FancyBboxPatch(
        (8.85, 2.1), 1.85, 1.8, boxstyle="round,pad=0.02,rounding_size=0.12",
        linewidth=2.0, edgecolor=p["good"], facecolor=p["panel"], zorder=2,
    )
    ax.add_patch(outcome)
    ax.text(9.78, 3.35, "4/5", ha="center", va="center", color=p["good"], fontsize=15,
            fontweight="bold", family="monospace", zorder=4)
    ax.text(9.78, 2.75, "voto\nmayoritario", ha="center", va="center", color=p["text"],
            fontsize=7.6, linespacing=1.25, zorder=4)
    ax.text(9.78, 1.55, "identidad correcta,\npese al ataque", ha="center", va="center",
            color=p["good"], fontsize=9.2, fontweight="bold", linespacing=1.35)

    fig.tight_layout(pad=0.4)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=p["bg"])
    plt.close(fig)
    return buf.getvalue()


@st.cache_data(show_spinner=False)
def _insider_threat_diagram_png() -> bytes:
    """Randomized smoothing resuelve el problema visible (izquierda) —
    pero en un sistema real alguien tiene que generar su ruido, lo que
    señala un punto concreto y señalable, el "origen del ruido"
    (círculo discontinuo), de donde brotan los NUEVOS VECTORES DE
    ATAQUE (hacer el ruido predecible / filtrarlo). La randomness
    auditable deja rastro del origen de la semilla (derecha); la
    filtración la frena otra pieza, la reserva cifrada de un solo uso. Compacto y no
    lineal a propósito: un spotlight con ramificación, no una cadena
    recta, para que se lea el salto conceptual "la matemática resuelve
    un problema y abre otro distinto", no un pipeline más."""
    import io

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch

    p = _INTRO_PALETTE
    fig, ax = plt.subplots(figsize=(11.6, 3.75), dpi=170)
    fig.patch.set_facecolor(p["bg"])
    ax.set_facecolor(p["bg"])
    ax.set_xlim(0, 12.6)
    ax.set_ylim(0, 4.05)
    ax.axis("off")

    def node(cx, cy, w, h, title, sub, edge, title_size=9.2, sub_size=7.2):
        box = FancyBboxPatch(
            (cx - w / 2, cy - h / 2), w, h, boxstyle="round,pad=0.02,rounding_size=0.1",
            linewidth=1.7, edgecolor=edge, facecolor=p["panel"], zorder=3,
        )
        ax.add_patch(box)
        ax.text(cx, cy + h * 0.2, title, ha="center", va="center", color=edge, fontsize=title_size,
                fontweight="bold", zorder=4, linespacing=1.2)
        ax.text(cx, cy - h * 0.26, sub, ha="center", va="center", color=p["subtext"], fontsize=sub_size,
                zorder=4, linespacing=1.25)

    top_y = 3.45
    node(2.1, top_y, 3.5, 1.05, "Randomized Smoothing", "neutraliza perturbaciones\npequeñas con un voto",
         p["good"], 8.8, 6.9)
    node(7.2, top_y, 4.1, 1.05, "¿Pero de dónde\nsale el ruido?", "¿quién lo controla?",
         p["accent_b"], 8.8, 6.9)
    ax.add_patch(FancyArrowPatch((3.85, top_y), (5.15, top_y), arrowstyle="-|>", mutation_scale=14,
                                  color=p["subtext"], linewidth=1.7, zorder=2))

    spot_x, spot_y = 7.2, 2.1
    ax.add_patch(Circle((spot_x, spot_y), 0.36, facecolor="none", edgecolor=p["bad"], linewidth=1.6,
                         linestyle=(0, (2, 2)), zorder=3))
    ax.add_patch(Circle((spot_x, spot_y), 0.06, facecolor=p["bad"], edgecolor="none", zorder=4))
    ax.add_patch(FancyArrowPatch((spot_x, top_y - 0.53), (spot_x, spot_y + 0.39), arrowstyle="-|>",
                                  mutation_scale=12, color=p["bad"], linewidth=1.5, linestyle="--", zorder=2))
    ax.text(spot_x + 0.52, spot_y - 0.03, "ORIGEN DEL RUIDO", ha="left", va="center", color=p["bad"],
            fontsize=8.0, fontweight="bold", zorder=5)

    bot_y = 0.68
    node(4.35, bot_y, 2.85, 0.92, "Hacerlo\npredecible", "semilla fija, sin que se note", p["bad"], 8.2, 6.6)
    node(8.0, bot_y, 2.85, 0.92, "Filtrar el ruido", "a un cómplice, antes del ataque", p["bad"], 8.2, 6.6)
    ax.add_patch(FancyArrowPatch((spot_x - 0.25, spot_y - 0.25), (4.7, bot_y + 0.48), arrowstyle="-|>",
                                  mutation_scale=11, color=p["bad"], linewidth=1.3, linestyle="--", zorder=2))
    ax.add_patch(FancyArrowPatch((spot_x + 0.06, spot_y - 0.35), (7.75, bot_y + 0.48), arrowstyle="-|>",
                                  mutation_scale=11, color=p["bad"], linewidth=1.3, linestyle="--", zorder=2))
    ax.text(6.15, 1.42, "NUEVOS VECTORES DE ATAQUE", ha="center", va="center", color=p["bad"],
            fontsize=7.9, fontweight="bold", style="italic", zorder=4)

    node(11.15, spot_y, 2.55, 1.55, "Randomness\nauditable", "deja rastro del\norigen de la semilla",
         p["accent_a"], 8.6, 7.0)
    ax.add_patch(FancyArrowPatch((spot_x + 0.36, spot_y - 0.12), (9.9, spot_y - 0.12), arrowstyle="-|>",
                                  mutation_scale=13, color=p["accent_a"], linewidth=1.8, zorder=2))

    fig.tight_layout(pad=0.25)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=p["bg"])
    plt.close(fig)
    return buf.getvalue()


@st.cache_data(show_spinner=False)
def _panda_attack_mechanism_png() -> bytes:
    """La ecuación completa de la Figura 1 de Goodfellow et al.: imagen
    limpia + patrón de ruido calculado = imagen adversaria. Reveal
    posterior a los 3 casos interactivos, explica el mecanismo con el
    caso más claro (ruido matemático puro, sin objeto físico de por
    medio, a diferencia de los otros dos casos)."""
    import io

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.image as mpimg
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    p = _INTRO_PALETTE
    fig, ax = plt.subplots(figsize=(11.2, 5.0), dpi=170)
    fig.patch.set_facecolor(p["bg"])
    ax.set_facecolor(p["bg"])
    ax.set_xlim(0, 11.6)
    ax.set_ylim(0, 5.0)
    ax.axis("off")

    panels = [
        (_ASSETS_DIR / "panda_clean.png", "x", "“panda”  57.7%", p["good"]),
        (_ASSETS_DIR / "panda_noise.png", "ε·sign(∇ₓJ)", "ruido calculado", p["accent_b"]),
        (_ASSETS_DIR / "panda_adversarial.png", "x + ε·sign(∇ₓJ)", "“gibbon”  99.3%", p["bad"]),
    ]
    for cx, (path, formula, label, accent) in zip((1.9, 5.8, 9.7), panels):
        screen = FancyBboxPatch(
            (cx - 1.55, 1.15), 3.1, 3.1, boxstyle="round,pad=0.02,rounding_size=0.1",
            linewidth=1.8, edgecolor=accent, facecolor=p["panel"], zorder=2,
        )
        ax.add_patch(screen)
        img = mpimg.imread(str(path))
        ax.imshow(img, extent=(cx - 1.3, cx + 1.3, 1.4, 4.0), zorder=3)
        ax.text(cx, 0.85, formula, ha="center", va="center", color=p["text"], fontsize=11,
                family="monospace", fontweight="bold", zorder=4)
        ax.text(cx, 0.45, label, ha="center", va="center", color=accent, fontsize=9.5,
                fontweight="bold", zorder=4)

    for x in (3.75, 7.65):
        ax.text(x, 2.7, "+" if x < 5 else "=", ha="center", va="center", color=p["subtext"],
                fontsize=28, fontweight="bold", zorder=4)

    ax.text(
        5.8, 4.7, "Goodfellow, Shlens y Szegedy, 2014 (ICLR 2015), Figura 1 — arxiv.org/abs/1412.6572",
        ha="center", va="center", color=p["subtext"], fontsize=8.4, style="italic",
    )

    fig.tight_layout(pad=0.4)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=p["bg"])
    plt.close(fig)
    return buf.getvalue()


def _render_reveal_slide(
    state_key, question, before_path, after_path, before_color, after_color,
    button_label, reveal_markdown,
):
    """Mecánica compartida por los 3 casos interactivos de la
    Introducción: pregunta + foto + botón hasta que se hace clic; al
    hacer clic persiste en `st.session_state` y la foto se funde en la
    respuesta con un crossfade CSS (`_crossfade_photo_html`) en vez de
    sustituirse de golpe. Pensado para una demo en vivo: cada clic queda
    fijado, no hay vuelta atrás dentro de la misma sesión (aunque se
    navegue a otro paso y se vuelva).

    La pregunta se renderiza SIEMPRE, en ambos estados, antes de la
    foto — si solo existiera en el estado "sin revelar" (como en la
    primera versión), al desaparecer tras el clic la foto saltaría hacia
    arriba para ocupar ese hueco. Manteniéndola fija, lo único que
    cambia por encima y a la izquierda/derecha de la foto es su
    contenido interno (crossfade), nunca su posición en la página."""
    revealed = st.session_state.get(state_key, False)
    st.markdown(
        f'<div style="text-align:center; font-size:1.3em; font-weight:600; '
        f'margin-bottom:0.5em">{question}</div>',
        unsafe_allow_html=True,
    )
    if not revealed:
        st.markdown(_framed_photo_html(before_path, before_color), unsafe_allow_html=True)
        _, col_btn, _ = st.columns([1, 1.2, 1])
        with col_btn:
            st.markdown('<div style="margin-top:0.6em"></div>', unsafe_allow_html=True)
            if st.button(
                button_label, key=f"{state_key}_btn", type="primary",
                width="stretch", icon=":material/psychology:",
            ):
                st.session_state[state_key] = True
                st.rerun()
    else:
        st.markdown(
            _crossfade_photo_html(before_path, after_path, before_color, after_color),
            unsafe_allow_html=True,
        )
        st.markdown('<div style="margin-top:0.6em"></div>', unsafe_allow_html=True)
        st.markdown(reveal_markdown, unsafe_allow_html=True)


_INTRO_STEP_LABELS = [
    "Portada", "Caso 1 · panda", "Caso 2 · señal",
    "Caso 3 · rostro", "Mecanismo", "La respuesta", "El insider",
]


def _intro_nav(suffix: str) -> None:
    """Barra de navegación tipo diapositivas — Anterior/Siguiente sobre
    `st.session_state["intro_step"]`, con un indicador de posición en
    medio. Se llama dos veces por paso (arriba y abajo) con `suffix`
    distinto porque las keys de los botones de Streamlit deben ser
    únicas en cada rerun."""
    step = st.session_state.get("intro_step", 0)
    col_prev, col_mid, col_next = st.columns([1, 2, 1])
    with col_prev:
        if st.button(
            "← Anterior", key=f"intro_nav_prev_{suffix}", width="stretch", disabled=step == 0,
        ):
            st.session_state["intro_step"] = step - 1
            st.rerun()
    with col_mid:
        st.markdown(
            f'<div style="text-align:center; color:#8B93A7; padding-top:0.55em; '
            f'font-family:monospace; font-size:0.9em;">'
            f'{step + 1} / {len(_INTRO_STEP_LABELS)} · {_INTRO_STEP_LABELS[step]}</div>',
            unsafe_allow_html=True,
        )
    with col_next:
        if st.button(
            "Siguiente →", key=f"intro_nav_next_{suffix}", width="stretch", type="primary",
            disabled=step == len(_INTRO_STEP_LABELS) - 1,
        ):
            st.session_state["intro_step"] = step + 1
            st.rerun()


@st.cache_resource(show_spinner="Entrenando el modelo de reconocimiento facial...")
def _cached_trained_model():
    from dp_smoothing.dataset import load_faces
    from dp_smoothing.model import FaceIdentityClassifier
    from dp_smoothing.train import evaluate_accuracy, train_classifier

    X_train, X_test, y_train, y_test = load_faces()
    # Semilla fija: el mismo modelo en cada sesión, con la misma huella de
    # pesos. Hace falta para que un auditor pueda recalcular cada decisión
    # registrada (D26), y hace que el modelo de la demo sea el mismo que el
    # de demo_examples/.
    torch.manual_seed(0)
    model = FaceIdentityClassifier()
    train_classifier(model, X_train, y_train, epochs=200, lr=1e-2)
    test_accuracy = evaluate_accuracy(model, X_test, y_test)
    return model, test_accuracy


def _record_inference(model, image, seed_id, seed_meta, store, result, hashing_drbg,
                      sigma, num_samples) -> tuple[str, str]:
    """Registra una decisión de la defensa en modo Real (D26): guarda el
    modelo y la foto, publica la auditoría de la semilla ya consumida y
    publica el registro de la decisión en Rekor. Nunca bloquea la defensa:
    cualquier fallo se devuelve como aviso."""
    import json
    import os

    from seed_management import inference_log as il

    try:
        fp = il.model_fingerprint(model)
        il.save_model_head(model, fp)
        input_sha, _ = il.save_input(image)
        exported = store.export_audit(seed_id)
        il.AUDITS_DIR.mkdir(parents=True, exist_ok=True)
        (il.AUDITS_DIR / f"{seed_id}.json").write_text(json.dumps(exported, indent=2, ensure_ascii=False))
        record = il.build_record(
            sequence=len(il.load_log()) + 1,
            seed_id=seed_id,
            seed_commitment_sha256=seed_meta["audit_record"]["commitment_sha256"],
            model_sha256=fp,
            input_sha256=input_sha,
            sigma=sigma,
            num_samples=num_samples,
            noise_sha256=hashing_drbg.sha256,
            noise_num_bytes=hashing_drbg.num_bytes,
            votes_per_label=result.votes_per_label,
            winning_label=result.winning_label,
        )
        instance = os.environ.get("INFERENCE_REKOR_INSTANCE", "production")
        entry = il.log_inference(record, instance=None if instance == "none" else instance)
    except Exception as exc:  # nunca tumbar la demo por el registro
        return "warning", f"No se pudo registrar la decisión: {type(exc).__name__}: {exc}"
    seq = entry["record"]["sequence"]
    if entry["rekor_entry"]:
        return "info", (
            f"Decisión #{seq} registrada y publicada en Rekor "
            f"({entry['rekor_entry']['instance']}, índice {entry['rekor_entry']['log_index']}). "
            "Auditable con `seed_pool/verify_inference.py --last`."
        )
    return "warning", (
        f"Decisión #{seq} registrada en local pero NO publicada en Rekor "
        f"({entry['publish_error']}). Sin publicación, no prueba que se registrara al decidir."
    )


def _face_tensor_to_png(image_1x1xHxW) -> bytes:
    import io

    import numpy as np
    from PIL import Image

    arr = (image_1x1xHxW[0, 0].detach().numpy() * 255).clip(0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _render_centered_panel(title: str, png_bytes: bytes, caption: str) -> None:
    """Título + imagen + caption, todo centrado horizontalmente.

    Dos intentos anteriores de dimensionar la imagen a mano (un `width`
    HTML fijo, luego `style="width:100%"`) no cambiaron nada visible —
    la imagen seguía diminuta pase lo que pase con el CSS, señal de que
    el problema no era el CSS del `<img>` en sí. En vez de seguir
    ajustando a ciegas, se usa `st.image(..., width='stretch')` — el
    mismo mecanismo NATIVO de Streamlit que ya funciona de forma
    fiable en el resto de la app (el diagrama del circuito, la grid del
    dataset) — para la imagen, y HTML solo para centrar el título y el
    caption alrededor.
    """
    st.markdown(
        f'<div style="text-align:center; font-weight:600; margin-bottom:0.3em">{title}</div>',
        unsafe_allow_html=True,
    )
    st.image(png_bytes, width='stretch')
    st.markdown(
        f'<div style="text-align:center; font-size:0.85em; opacity:0.7; '
        f'margin-top:-0.8em">{caption}</div>',
        unsafe_allow_html=True,
    )


def _diff_tensor_to_png(before, after, colormap: bool = True) -> bytes:
    """Visualiza el patrón de ruido añadido: |after - before|, normalizado
    al máximo real de esa imagen (la perturbación real es demasiado
    pequeña para apreciarla directamente, incluso cuando ya basta para
    engañar al modelo).

    `colormap=True` (por defecto): coloreado con un colormap perceptual
    (inferno) — una imagen en gris oscuro se pierde visualmente sobre el
    tema oscuro de la interfaz, colores vivos se ven bien sobre
    cualquier fondo. `colormap=False`: escala de grises normal, para
    quien prefiera ver el patrón "tal cual".
    """
    import io

    import numpy as np
    from PIL import Image

    diff = np.abs((after - before)[0, 0].detach().numpy())
    peak = diff.max()
    normalized = diff / peak if peak > 0 else diff

    if colormap:
        import matplotlib

        arr = (matplotlib.colormaps["inferno"](normalized)[:, :, :3] * 255).astype(np.uint8)
    else:
        arr = (normalized * 255).clip(0, 255).astype(np.uint8)

    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


_NIST_STS_DIR = Path(__file__).resolve().parent.parent / "nist_sts_validation"


def _load_nist_sts_summary() -> dict | None:
    """Lee y resume la validación NIST SP 800-22 (STS) ya archivada en
    `nist_sts_validation/` (ver el README de esa carpeta) — no se
    recalcula nada aquí, solo se muestra lo que hay. Sin decorador de
    caché a propósito: son un par de ficheros de texto pequeños, y así
    basta con recargar la página para ver un resultado nuevo (p.ej. tras
    repetir la corrida con una semilla de hardware cuántico real durante
    el hackathon) sin reiniciar el servidor de Streamlit.
    """
    import json
    import re

    metadata_path = _NIST_STS_DIR / "metadata.json"
    report_path = _NIST_STS_DIR / "finalAnalysisReport.txt"
    if not metadata_path.exists() or not report_path.exists():
        return None

    metadata = json.loads(metadata_path.read_text())

    # Cada línea de datos del informe de `assess`: 10 columnas de conteo
    # (C1..C10, el histograma de p-valores en 10 cubos), un p-valor de
    # uniformidad (o "----" si no aplica, p.ej. Random Excursions con
    # pocos cruces por cero), una proporción "N/M", y el nombre del
    # test. Varias filas comparten test (148 plantillas distintas en
    # NonOverlappingTemplate, 8/18 estados en Random Excursions
    # (Variant)) — se agregan sumando pass/total de todas sus filas.
    data_row = re.compile(r"^(?:\s*\d+){10}\s+\S+\s+\d+/\d+\s+\S+\s*$")
    by_test: dict[str, dict] = {}
    for line in report_path.read_text().splitlines():
        if not data_row.match(line):
            continue
        parts = line.split()
        test_name, prop, pvalue = parts[-1], parts[-2], parts[-3]
        num, den = (int(x) for x in prop.split("/"))
        entry = by_test.setdefault(test_name, {"pass": 0, "total": 0, "min_pvalue": None})
        entry["pass"] += num
        entry["total"] += den
        if pvalue != "----":
            pv = float(pvalue)
            if entry["min_pvalue"] is None or pv < entry["min_pvalue"]:
                entry["min_pvalue"] = pv

    # Rango aceptable de proporción de secuencias que pasan, según NIST
    # SP 800-22 §4.2.1: p̂ ± 3·sqrt(p̂(1-p̂)/m), con p̂ = 1-alpha — la
    # misma fórmula que `assess` imprime al pie de su propio informe.
    alpha = 0.01
    p_hat = 1 - alpha
    rows = []
    for test_name, entry in sorted(by_test.items()):
        m = entry["total"]
        min_proportion = p_hat - 3 * math.sqrt(p_hat * alpha / m) if m else 0.0
        proportion_ok = m > 0 and (entry["pass"] / m) >= min_proportion
        uniformity_ok = entry["min_pvalue"] is None or entry["min_pvalue"] > 0.0001
        rows.append(
            {
                "test": test_name,
                "pass": entry["pass"],
                "total": m,
                "min_pvalue": entry["min_pvalue"],
                "ok": proportion_ok and uniformity_ok,
            }
        )

    return {
        "metadata": metadata,
        "rows": rows,
        "num_tests": len(rows),
        "num_tests_ok": sum(1 for r in rows if r["ok"]),
        "all_pass": all(r["ok"] for r in rows),
    }


@st.cache_data(show_spinner=False)
def _cached_drbg_throughput_benchmark() -> dict:
    """Mide en vivo, en esta máquina, cuántas 'copias ruidosas' de una
    foto (64x64, el tamaño real del dataset del Bloque 3) puede generar
    el DRBG por segundo. No es una cifra de marketing — se mide de
    verdad al cargar esta pestaña, una sola vez por sesión. Semilla de
    prueba desechable (no toca la reserva real de semillas validadas por XEB
    del Bloque 2).
    """
    import time

    from seed_management.drbg import HmacDrbg

    height, width = 64, 64
    num_pixels = height * width
    # Misma fórmula que dp_smoothing/smoothing.py: Box-Muller gasta un
    # uint32 (4 bytes) por valor gaussiano, en pares.
    bytes_per_copy = ((num_pixels + 1) // 2) * 4 * 2

    drbg = HmacDrbg(entropy=bytes(range(64)))
    num_calls = 300
    t0 = time.perf_counter()
    for _ in range(num_calls):
        drbg.generate(bytes_per_copy)
    elapsed = time.perf_counter() - t0

    return {
        "bytes_per_copy": bytes_per_copy,
        "copies_per_sec": num_calls / elapsed,
    }


@st.cache_data(show_spinner="Calculando el estado del qubit...")
def _cached_bloch_payload(steps_key: tuple[tuple[str, float], ...]) -> dict:
    steps = [{"axis": axis, "angle": angle} for axis, angle in steps_key]
    return run_bloch_isolated(steps)


@st.cache_data(show_spinner="Redibujando el circuito...")
def _cached_circuit_image(num_qubits: int, depth: int, seed: int, color_mode: str) -> dict:
    return run_circuit_image_isolated(num_qubits, depth, seed, color_mode)


st.set_page_config(
    page_title="Randomness auditable",
    page_icon=":material/blur_on:",
    layout="wide",
    # Plegada al abrir: solo hace falta en el Bloque 1 y en un proyector
    # quita mucho espacio a la demo.
    initial_sidebar_state="collapsed",
)

# El título de marca ("Randomness auditable... IBM") vive dentro de la
# pestaña Resumen, no aquí arriba — la Introducción abre con un gancho
# de storytelling puro, sin branding, ver `with tab_intro` más abajo.

# ---------------------------------------------------------------------
# Controles (barra lateral) — siempre visibles, sean cuales sean los
# bloques que haya renderizados en el cuerpo de la página.
# ---------------------------------------------------------------------
with st.sidebar:
    st.header("Parámetros del circuito", icon=":material/tune:")
    num_qubits = st.slider("Número de qubits", min_value=4, max_value=16, value=8)
    depth = st.slider("Profundidad (nº de capas)", min_value=1, max_value=30, value=16)
    shots = st.select_slider(
        "Shots (nº de ejecuciones)", options=[500, 1000, 2000, 4000, 8000], value=4000
    )

    st.subheader("¿Qué circuito se ejecuta?")
    seed_source_label = st.radio(
        "Fuente de la semilla que decide el circuito",
        options=["Manual (desarrollo)", "Hash de blockchain (auditable)"],
        help=(
            "La semilla decide qué rotaciones y qué entrelazamiento tiene "
            "el circuito. 'Manual' es solo para desarrollo/reproducibilidad. "
            "'Hash de blockchain' deriva la semilla del último bloque de "
            "Bitcoin minado. El equipo no puede elegir ese hash ni "
            "conocerlo de antemano, y cualquiera puede recalcularlo y "
            "verificar que el circuito no se eligió a conveniencia. "
            "(Un minero sí tiene cierto margen sobre el bloque: sirve "
            "como compromiso público, no como fuente incorruptible.)"
        ),
    )
    seed_source = "public" if seed_source_label.startswith("Hash") else "manual"

    if seed_source == "manual":
        seed = st.number_input("Semilla aleatoria", min_value=0, value=42, step=1)
    else:
        seed = 0
        st.caption("Se consultará el último bloque de Bitcoin al pulsar ejecutar.")

    st.caption(
        "Con 15-20 capas el circuito aún puede no estar del todo "
        "'mezclado' — ver la sección de abajo sobre profundidad."
    )

    run_clicked = st.button(
        "Generar y ejecutar circuito",
        icon=":material/play_arrow:",
        type="primary",
        width='stretch',
    )

# =======================================================================
# Navegación — un bloque por pestaña, más un resumen que enlaza la tesis
# completa. Todo el contenido de cada pestaña se sigue calculando en cada
# rerun (Streamlit no hace lazy-render de pestañas por defecto), así que
# esto es puramente de presentación: no cambia qué se calcula ni cuándo.
#
# La barra de pestañas se oculta con CSS (no hay API de Streamlit para
# ocultar `st.tabs` condicionalmente) hasta que se pulsa "Comenzar
# demostración en vivo" al final de la Introducción — antes de eso, la
# única navegación visible es el carrusel de pasos, a propósito, para
# una presentación en vivo sin distracciones. Selector doble
# (`role="tablist"` y `data-baseweb="tab-list"`) porque el atributo
# exacto que expone Streamlit ha cambiado entre versiones.
# =======================================================================
if not st.session_state.get("demo_started", False):
    st.markdown(
        "<style>"
        '[data-testid="stTabs"] [role="tablist"], '
        '[data-testid="stTabs"] [data-baseweb="tab-list"] { display: none !important; }'
        "</style>",
        unsafe_allow_html=True,
    )

tab_intro, tab_demo, tab_overview, tab_b1, tab_b2, tab_b3, tab_conclusion = st.tabs(
    [
        ":material/bolt: Introducción",
        ":material/movie: Demo",
        ":material/hub: Resumen",
        ":material/scatter_plot: Bloque 1 · Fuente cuántica",
        ":material/vpn_key: Bloque 2 · Semillas y ruido",
        ":material/shield_person: Bloque 3 · Ataque y defensa",
        ":material/flag: Bloque 4 · Conclusión",
    ]
)

# =======================================================================
# DEMO — la presentación en tres actos (ver ui/demo_tab.py)
# =======================================================================
with tab_demo:
    from ui.demo_tab import render as _render_demo_tab

    _demo_model, _ = _cached_trained_model()
    _demo_images, _demo_labels = _cached_faces_dataset()
    _render_demo_tab(
        _demo_model, _demo_images, _demo_labels,
        to_png=_face_tensor_to_png,
        diff_png=lambda before, after: _diff_tensor_to_png(before, after, colormap=True),
        record_inference=_record_inference,
    )

with tab_intro:
    _intro_step = st.session_state.get("intro_step", 0)
    if _intro_step > 0:
        _intro_nav("top")
        st.write("")

    if _intro_step == 0:
        st.markdown(
            '<div style="text-align:center; padding: 2.2em 0 0.4em 0">'
            '<div style="font-size:min(3.2em, 8vw); font-weight:800; line-height:1.22; '
            'color:#F3F5FC; text-shadow: 0 0 18px rgba(108,92,231,0.85), '
            '0 0 46px rgba(34,211,238,0.45); letter-spacing:0.01em;">'
            "Una IA no ve lo que tú ves.</div>"
            '<div style="font-size:min(1.6em, 4.2vw); font-weight:500; color:#C7CCDC; '
            'margin-top:0.55em; line-height:1.5;">'
            "Ve un mapa de números, interpretado por un sistema de pesos "
            "neuronales.</div>"
            '<div style="font-size:min(1.6em, 4.2vw); font-weight:700; margin-top:0.25em; '
            'color:#FF6161; text-shadow: 0 0 18px rgba(239,68,68,0.8);">'
            "Ese mapa se puede atacar.</div>"
            "</div>",
            unsafe_allow_html=True,
        )
        st.write("")
        _, col_start, _ = st.columns([1, 1.2, 1])
        with col_start:
            if st.button(
                "Comenzar", key="intro_start_btn", type="primary",
                width="stretch", icon=":material/arrow_forward:",
            ):
                st.session_state["intro_step"] = 1
                st.rerun()

    elif _intro_step == 1:
        st.subheader("Caso 1 — el panda", icon=":material/image_search:")
        _render_reveal_slide(
            "intro_reveal_panda",
            "¿Qué ves aquí?",
            _ASSETS_DIR / "panda_clean.png",
            _ASSETS_DIR / "gibbon_target.jpg",
            _INTRO_PALETTE["good"],
            _INTRO_PALETTE["bad"],
            "Pregúntale a la IA",
            '<div style="text-align:center; font-size:1.3em; font-weight:700; margin:0.3em 0 0.6em">'
            '<span style="color:#2ECC71">PANDA · 57.7%</span>&nbsp;&nbsp;→&nbsp;&nbsp;'
            '<span style="color:#EF4444">GIBÓN · 99.3%</span></div>\n\n'
            "Nadie tocó el modelo ni robó sus pesos. Bastó con saber "
            "exactamente hacia dónde empujar cada píxel — un cálculo "
            "matemático exacto, invisible al ojo humano.\n\n"
            "*Goodfellow, Shlens y Szegedy, 2014 (ICLR 2015) — arxiv.org/abs/1412.6572*",
        )

    elif _intro_step == 2:
        st.subheader("Caso 2 — la señal", icon=":material/traffic:")
        _render_reveal_slide(
            "intro_reveal_stop",
            "¿Y esta señal?",
            _ASSETS_DIR / "stop_sign_perturbed.png",
            _ASSETS_DIR / "speed_limit_45_target.png",
            _INTRO_PALETTE["good"],
            _INTRO_PALETTE["bad"],
            "Pregúntale a la IA",
            '<div style="text-align:center; font-size:1.3em; font-weight:700; margin:0.3em 0 0.6em">'
            '<span style="color:#2ECC71">STOP</span>&nbsp;&nbsp;→&nbsp;&nbsp;'
            '<span style="color:#EF4444">LÍMITE 45 · 84.8%</span></div>\n\n'
            "Unas pocas pegatinas, discretas, sobre un cartel real — "
            "grabadas desde un coche en movimiento, no en un laboratorio. "
            "Del mundo digital al mundo físico.\n\n"
            "*Eykholt et al., CVPR 2018, Figura 1*",
        )

    elif _intro_step == 3:
        st.subheader("Caso 3 — el rostro", icon=":material/face:")
        _render_reveal_slide(
            "intro_reveal_glasses",
            "¿A quién reconoces aquí?",
            _ASSETS_DIR / "glasses_attacker.png",
            _ASSETS_DIR / "glasses_target_milla_jovovich.png",
            _INTRO_PALETTE["good"],
            _INTRO_PALETTE["bad"],
            "Pregúntale al sistema",
            '<div style="text-align:center; font-size:1.3em; font-weight:700; margin:0.4em 0 0.8em">'
            '<span style="color:#2ECC71">LUJO BAUER</span>&nbsp;&nbsp;→&nbsp;&nbsp;'
            '<span style="color:#EF4444">MILLA JOVOVICH · 87.87%</span></div>\n\n'
            "Es Lujo Bauer, uno de los propios autores del estudio "
            "(Sharif et al., CCS 2016) — con gafas impresas en casa por "
            "menos de un dólar. Este es el caso que más importa para "
            "nuestro caso de uso: control de acceso biométrico.",
        )

    elif _intro_step == 4:
        st.subheader("Así funciona el ataque", icon=":material/function:")
        st.markdown(
            "El panda es el caso más limpio: solo hace falta sumar un "
            "patrón calculado con precisión matemática exacta contra el "
            "propio modelo — imperceptible al ojo humano, suficiente "
            "para cambiar el veredicto."
        )
        _, col_img, _ = st.columns([1, 5, 1])
        with col_img:
            st.image(_panda_attack_mechanism_png(), width="stretch")
        st.caption(
            "La señal de STOP y las gafas siguen la misma idea, pero con "
            "una perturbación física en vez de matemática pura — "
            "pegatinas y un patrón impreso, no ruido invisible en cada píxel."
        )

    elif _intro_step == 5:
        st.subheader("La respuesta: Randomized Smoothing", icon=":material/how_to_vote:")
        st.caption("No confíes en una sola mirada")
        st.markdown(
            "Los tres ataques anteriores están calibrados con precisión "
            "quirúrgica contra **una imagen exacta**. *Randomized "
            "smoothing* (Cohen et al., 2019) rompe esa precisión a "
            "propósito: genera copias ruidosas de la misma foto y deja "
            "que voten — el voto mayoritario vuelve a la identidad correcta."
        )
        _, col_img, _ = st.columns([1, 5, 1])
        with col_img:
            st.image(_smoothing_vote_diagram_png(), width="stretch")
        st.caption(
            "Esta es exactamente la defensa que puedes atacar y ver en vivo en el Bloque 3 de esta demo."
        )

    elif _intro_step == 6:
        st.subheader("Pero... ¿quién genera el ruido que te protege?", icon=":material/dark_mode:")
        st.markdown(
            "Randomized smoothing resuelve el problema visible, y su "
            "garantía matemática no depende de quién genere el ruido. "
            "Pero en un sistema real alguien tiene que generarlo, y ahí "
            "nacen **nuevos vectores de ataque**: un insider con acceso "
            "de administrador puede **hacer el ruido predecible sin que "
            "se note** o **filtrarle el ruido exacto a un cómplice**. La "
            "defensa deja de funcionar aunque los números digan lo "
            "contrario."
        )
        _, col_img, _ = st.columns([1, 5, 1])
        with col_img:
            st.image(_insider_threat_diagram_png(), width="stretch")
        st.caption(
            "La randomness auditable no mejora los números de smoothing "
            "frente a un buen generador clásico. Lo que aporta es un "
            "rastro auditable de dónde salió cada semilla, así que "
            "sustituirla en secreto no pasa desapercibido. Contra la "
            "filtración protege otra pieza: la reserva cifrada de "
            "semillas de un solo uso (Bloque 2)."
        )
        _, col_cta, _ = st.columns([1, 1.6, 1])
        with col_cta:
            if st.button(
                "Comenzar demostración en vivo", key="intro_start_demo_btn",
                type="primary", width="stretch", icon=":material/play_arrow:",
            ):
                st.session_state["demo_started"] = True
                st.toast("Menú desbloqueado — elige el bloque para continuar.", icon="🚀")
                st.rerun()

with tab_overview:
    st.title("Randomness auditable sobre hardware de IBM", icon=":material/hub:")
    st.caption(
        "Aleatoriedad auditable generada con un ordenador cuántico de IBM, "
        "usada como fuente de ruido para defender un modelo de "
        "reconocimiento facial frente a ataques adversarios."
    )
    st.subheader("El pipeline completo, de un vistazo", icon=":material/route:")
    st.markdown(
        "> Reforzamos la seguridad de un sistema de IA frente a ataques "
        "malintencionados con una fuente de aleatoriedad cuya procedencia "
        "puede auditar un tercero, en vez de asumir sin más que un "
        "generador de software es honesto."
    )

    col_b1, col_arrow1, col_b2, col_arrow2, col_b3 = st.columns(
        [4, 0.6, 4, 0.6, 4], vertical_alignment="center"
    )
    with col_b1:
        with st.container(border=True):
            st.markdown(":material/scatter_plot: **Bloque 1 · Fuente cuántica**")
            st.caption("RCS + XEB — simulador en esta demo, intercambiable por hardware real de IBM")
            st.write(
                "Un circuito aleatorio se ejecuta y se mide qué tan bien "
                "reproduce la estadística cuántica esperada: el XEB score."
            )
    with col_arrow1:
        st.subheader("→", text_alignment="center")
    with col_b2:
        with st.container(border=True):
            st.markdown(":material/vpn_key: **Bloque 2 · Semillas y ruido**")
            st.caption("HMAC_DRBG — NIST SP 800-90A")
            st.write(
                "El resultado validado por XEB se convierte en una semilla y se "
                "expande en el volumen de ruido que necesitan los modelos."
            )
    with col_arrow2:
        st.subheader("→", text_alignment="center")
    with col_b3:
        with st.container(border=True):
            st.markdown(":material/shield_person: **Bloque 3 · Ataque y defensa**")
            st.caption("Randomized smoothing — Cohen et al.")
            st.write(
                "Ese ruido auditable defiende un clasificador facial "
                "frente a una perturbación adversaria dirigida."
            )

    st.subheader("Qué aporta la parte cuántica — y qué no", icon=":material/balance:")
    col_no, col_yes = st.columns(2)
    with col_no:
        with st.container(border=True):
            st.markdown(":material/close: **No mejora los números**")
            st.write(
                "El ε de privacidad diferencial o el radio certificado de "
                "smoothing no cambian frente a un buen CSPRNG clásico: "
                "matemáticamente, ruido es ruido."
            )
    with col_yes:
        with st.container(border=True):
            st.markdown(":material/verified: **Sí aporta auditabilidad**")
            st.write(
                "Un registro auditable de dónde salió cada semilla: qué "
                "circuito se ejecutó (fijado por un bloque de Bitcoin), en "
                "qué backend de IBM y cuándo, con qué XEB, y cómo se derivó "
                "la semilla. Un generador de software no deja ese rastro."
            )

    st.subheader("El caso de uso", icon=":material/fingerprint:")

    col_story, col_teaser = st.columns([2.6, 1], vertical_alignment="center")
    with col_story:
        st.markdown(
            "*Control de fronteras, primera hora de la mañana. Cada "
            "pasajero se valida contra una base de identidades "
            "autorizadas en menos de un segundo.* Escenario "
            "ilustrativo, sin ninguna identidad real (ver el aviso al "
            "pie de esta sección). Dos adversarios muy distintos "
            "intentan romperlo, cada uno desde un extremo del "
            "pipeline:"
        )
    with col_teaser:
        teaser_images, teaser_labels = _cached_faces_dataset()
        teaser_idx = (teaser_labels == 0).nonzero(as_tuple=True)[0][0].item()
        _render_centered_panel(
            "Identidad #0",
            _face_tensor_to_png(teaser_images[teaser_idx : teaser_idx + 1]),
            "la misma foto que puedes atacar y defender en el Bloque 3",
        )

    col_case1, col_case2 = st.columns(2)
    with col_case1:
        with st.container(border=True):
            st.markdown(":material/bug_report: **Caso 1 — el pasajero con gafas adversarias**")
            st.write(
                "Se pone unas gafas con un patrón impreso (gafas "
                "adversarias, Sharif et al., CCS 2016) para que el "
                "sistema le confunda con otra identidad — a simple "
                "vista sigue siendo la misma cara."
            )
            st.badge("Demo en vivo · Bloque 3 (versión digital)", icon=":material/play_arrow:", color="violet")
            st.caption(
                "En la demo: la versión digital del mismo mecanismo, una "
                "perturbación pequeña repartida por toda la foto. "
                "Randomized smoothing, sembrado con ruido auditable, vota "
                "entre copias ruidosas y la neutraliza. Las gafas físicas "
                "son una perturbación grande y concentrada: no está "
                "demostrado que esta defensa las pare."
            )
    with col_case2:
        with st.container(border=True):
            st.markdown(":material/vpn_key: **Caso 2 — el insider que controla el ruido**")
            st.write(
                "No toca ninguna foto: tiene acceso a la infraestructura "
                "que genera el ruido «aleatorio» y lo aprovecha de dos "
                "formas distintas."
            )
            st.markdown(
                "- **Degradar el ruido** — sustituye la semilla validada "
                "por XEB por una fija que él conoce, o baja sigma casi a "
                "cero. El código corre igual, pero la defensa queda "
                "inutilizada sin que se note en los logs."
            )
            st.badge(
                "Pruébalo · sigma al mínimo en Bloque 3",
                icon=":material/play_arrow:",
                color="violet",
            )
            st.markdown(
                "- **Filtrar el ruido a un cómplice** — le pasa al "
                "atacante de las gafas los valores exactos de ruido "
                "*antes* de que ataque, así optimiza su perturbación "
                "contra ese ruido concreto en vez de contra ruido "
                "genérico impredecible."
            )
            st.badge(
                "Diseño documentado, sin demo en vivo",
                icon=":material/description:",
                color="gray",
            )
            st.caption(
                "Cada una se frena con una pieza distinta. Una semilla "
                "sustituida no cuadra con su registro auditable (circuito "
                "fijado por Bitcoin, job de IBM, XEB). La filtración la "
                "dificulta la reserva cifrada de un solo uso. Sigma es un "
                "parámetro de configuración, no del generador: la "
                "auditoría de la semilla no lo cubre."
            )

    st.image(_attack_vectors_diagram_png(), width='stretch')

    st.caption(
        "«Filtrar el ruido a un cómplice» y el entrenamiento con "
        "privacidad diferencial (DP-SGD) comparten la misma tesis y el "
        "mismo DRBG del Bloque 2, pero quedan como diseño documentado "
        "— sin demo en vivo — para mantener el foco en reconocimiento "
        "facial durante el tiempo del hackathon."
    )

# =======================================================================
# BLOQUE 1 — Random Circuit Sampling (RCS) + Cross-Entropy Benchmarking
# =======================================================================
with tab_b1:
    st.header(
        "Bloque 1 — Random Circuit Sampling (RCS) + Cross-Entropy Benchmarking (XEB)",
        icon=":material/scatter_plot:",
    )
    st.caption(
        "Random Circuit Sampling + Cross-Entropy Benchmarking. Todo "
        "corriendo en simulador; el backend es intercambiable por "
        "hardware real más adelante sin cambiar este flujo."
    )

    with st.expander("¿Qué estoy viendo en esta sección?", icon=":material/lightbulb:"):
        st.markdown(
            """
            Este es el primer eslabón del proyecto: la fuente de
            aleatoriedad.

            1. **Generamos un circuito cuántico aleatorio.** Cada qubit
               recibe rotaciones al azar y se entrelazan en un patrón tipo
               "ajedrez".
            2. **Lo ejecutamos** (aquí, en un simulador) y observamos qué
               bitstrings (cadenas de 0s y 1s) salen.
            3. **Medimos qué tan buena es esa aleatoriedad** con el XEB
               score: comparamos lo observado contra lo que un simulador
               *ideal, sin ruido* predice. Un score cercano a **1** indica
               una fuente de calidad; cercano a **0**, indistinguible de
               ruido/uniforme.

            Los bitstrings de un circuito con buen XEB score son los que,
            más adelante, se convertirán en la semilla validada por XEB
            (Bloque 2).
            """
        )

    with st.expander("Esfera de Bloch — qué le hace cada rotación a un qubit", icon=":material/public:"):
        st.markdown(
            "Cada qubit se puede representar como un punto sobre la "
            "superficie de una esfera: el **polo norte** es el estado "
            "`|0⟩`, el **polo sur** es `|1⟩`, y el **ecuador** es una "
            "superposición 50/50. `rx`, `ry`, `rz` giran ese punto "
            "alrededor del eje X, Y o Z de la esfera, por el ángulo que "
            "elijas — exactamente las mismas puertas que usa el "
            "generador de circuitos RCS de abajo, aplicadas aquí a un "
            "solo qubit para que se vea el efecto aislado."
        )

        if "bloch_steps" not in st.session_state:
            st.session_state["bloch_steps"] = []

        col_axis, col_angle, col_buttons = st.columns([1, 2, 1])
        with col_axis:
            bloch_axis = st.selectbox(
                "Eje de rotación", options=["rx", "ry", "rz"], key="bloch_axis"
            )
        with col_angle:
            bloch_angle_deg = st.slider(
                "Ángulo (grados)", min_value=0, max_value=360, value=90, step=15, key="bloch_angle"
            )
        with col_buttons:
            st.write("")
            st.write("")
            add_step = st.button("Aplicar rotación", icon=":material/add:", width='stretch')
            reset_steps = st.button("Reiniciar a |0⟩", icon=":material/restart_alt:", width='stretch')

        if reset_steps:
            st.session_state["bloch_steps"] = []
        if add_step:
            st.session_state["bloch_steps"].append(
                {"axis": bloch_axis, "angle": bloch_angle_deg * math.pi / 180}
            )

        bloch_steps_state = st.session_state["bloch_steps"]
        if bloch_steps_state:
            steps_readable = " → ".join(
                f"{s['axis']}({round(s['angle'] * 180 / math.pi)}°)" for s in bloch_steps_state
            )
            st.caption(f"Secuencia aplicada desde |0⟩: {steps_readable}")
        else:
            st.caption("Estado inicial |0⟩ (polo norte) — sin rotaciones aplicadas todavía.")

        # Cacheado por el valor de los pasos: sin esto, cualquier
        # interacción con CUALQUIER control de la página (no solo los de
        # esta sección) dispara un rerun completo de Streamlit que
        # recalculaba este estado de cero cada vez, y el spinner
        # aparecía/desaparecía constantemente empujando el contenido de
        # abajo. `show_spinner` aquí solo se activa cuando de verdad hay
        # un cálculo nuevo (cache miss), no en cada rerun.
        steps_key = tuple((s["axis"], s["angle"]) for s in bloch_steps_state)
        try:
            bloch_payload = _cached_bloch_payload(steps_key)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Fallo al calcular el estado: {exc}")
            bloch_payload = None

        if bloch_payload is not None:
            col_sphere, col_amps, _col_spacer = st.columns([1, 1, 2])
            with col_sphere:
                bloch_png = base64.b64decode(bloch_payload["bloch_png_b64"])
                st.image(bloch_png, width=260)
            with col_amps:
                st.metric("P(medir 0)", f"{bloch_payload['prob_0']:.3f}")
                st.metric("P(medir 1)", f"{bloch_payload['prob_1']:.3f}")
                st.caption(f"amplitud|0⟩ = {bloch_payload['amplitude_0']}")
                st.caption(f"amplitud|1⟩ = {bloch_payload['amplitude_1']}")

    if run_clicked:
        spinner_msg = (
            "Consultando el último bloque de Bitcoin, generando circuito, "
            "ejecutando en el simulador y calculando XEB..."
            if seed_source == "public"
            else "Generando circuito, ejecutando en el simulador y calculando XEB..."
        )
        with st.spinner(spinner_msg):
            try:
                payload = run_experiment_isolated(
                    num_qubits=num_qubits,
                    depth=depth,
                    shots=shots,
                    seed=int(seed),
                    seed_source=seed_source,
                )
            except Exception as exc:  # noqa: BLE001 - se muestra al usuario tal cual
                st.error(f"Fallo al ejecutar el experimento: {exc}")
                payload = None
        if payload is not None:
            st.session_state["payload"] = payload
            st.session_state["payload_params"] = (num_qubits, depth, shots, seed)

    payload = st.session_state.get("payload")

    if payload is None:
        st.info(
            "Configura los parámetros en la barra lateral y pulsa "
            "**Generar y ejecutar circuito**.",
            icon=":material/tune:",
        )
    else:
        num_qubits, depth, shots, seed = st.session_state["payload_params"]

        # -----------------------------------------------------------------
        # Procedencia de la semilla que decidió el circuito
        # -----------------------------------------------------------------
        if payload.get("seed_source") == "public":
            block_hash = payload["public_block_hash"]
            block_height = payload["public_block_height"]
            st.success(
                f"Circuito derivado del bloque de Bitcoin **#{block_height}** "
                f"(hash `{block_hash[:16]}…{block_hash[-8:]}`) — el equipo no pudo elegir "
                f"ni predecir este circuito de antemano. Verificable en "
                f"[blockstream.info/block/{block_hash[:12]}…](https://blockstream.info/block/{block_hash}).",
                icon=":material/link:",
            )
        else:
            st.info(
                f"Semilla manual `{payload['seed_used']}` — solo para desarrollo, "
                "no auditable públicamente. Usa 'Hash de blockchain' en la barra "
                "lateral para el modo auditable.",
                icon=":material/edit_note:",
            )

        # -----------------------------------------------------------------
        # Paso 1 — circuito generado
        # -----------------------------------------------------------------
        st.subheader("1. Circuito RCS generado", icon=":material/polyline:")

        _COLOR_MODE_LABELS = {
            "Normal": "normal",
            "Resaltar solo CNOT (ver el patrón ajedrez)": "highlight_cnot",
            "Resaltar todo menos CNOT": "highlight_rotations",
        }
        color_mode_label = st.radio(
            "Colores del diagrama", options=list(_COLOR_MODE_LABELS), horizontal=True
        )
        color_mode = _COLOR_MODE_LABELS[color_mode_label]

        col_circuit, col_meta = st.columns([3, 1])

        with col_circuit:
            try:
                circuit_image_payload = _cached_circuit_image(
                    num_qubits, depth, payload["seed_used"], color_mode
                )
                circuit_png = base64.b64decode(circuit_image_payload["circuit_png_b64"])
                st.image(circuit_png, width='stretch')
            except Exception as exc:  # noqa: BLE001
                st.error(f"Fallo al dibujar el circuito: {exc}")

        with col_meta:
            st.metric("Qubits", num_qubits)
            st.metric("Capas", depth)
            st.metric("Puertas totales", payload["num_gates"])

        # -----------------------------------------------------------------
        # Paso 2 — resultados de la ejecución
        # -----------------------------------------------------------------
        st.subheader("2. Resultados de la ejecución", icon=":material/bar_chart:")

        counts = payload["counts"]
        top_counts = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:20]
        bar_fig = go.Figure(
            go.Bar(
                x=[bs for bs, _ in top_counts],
                y=[c for _, c in top_counts],
                marker_color="#6C5CE7",
            )
        )
        bar_fig.update_layout(
            title=f"Bitstrings más frecuentes (top 20 de {len(counts)} distintos observados)",
            xaxis_title="Bitstring medido",
            yaxis_title="Nº de veces observado",
            # Sin esto, Plotly interpreta bitstrings como "0000"/"1101"
            # como NÚMEROS decimales y los coloca en una escala continua
            # 0-1111, dejando huecos enormes donde no cae ningún
            # bitstring exacto. 'category' fuerza a tratar cada uno como
            # una etiqueta de texto independiente, en el orden en que
            # aparecen (ya ordenado por frecuencia).
            xaxis_type="category",
            xaxis_tickangle=-45,
            height=400,
            margin=dict(t=50, b=100),
        )
        st.plotly_chart(bar_fig, width='stretch')
        st.caption(
            f"Total de shots: {shots}. Bitstrings distintos observados: "
            f"{len(counts)} de {2**num_qubits} posibles."
        )

        # -----------------------------------------------------------------
        # Paso 3 — XEB score
        # -----------------------------------------------------------------
        st.subheader("3. Calidad de la aleatoriedad — XEB score", icon=":material/insights:")

        xeb_score = payload["xeb_score"]
        col_score, col_interp = st.columns([1, 2])
        with col_score:
            st.metric(
                "XEB fidelity",
                f"{xeb_score:.3f}",
                delta=f"{xeb_score - 1:.3f} vs. ideal (1.0)",
                delta_color="off",
            )

        with col_interp:
            if xeb_score > 1.3:
                st.warning(
                    "Score notablemente por encima de 1: el circuito probablemente "
                    "aún no está lo bastante 'mezclado'. Prueba a subir la "
                    "profundidad (ver sección de abajo).",
                    icon=":material/warning:",
                )
            elif xeb_score < 0.3:
                st.error(
                    "Score cercano a 0: la salida es prácticamente indistinguible "
                    "de ruido uniforme — no serviría como fuente de semilla.",
                    icon=":material/error:",
                )
            else:
                st.success(
                    "Score razonablemente cercano a 1: buena evidencia de calidad "
                    "de muestreo cuántico.",
                    icon=":material/check_circle:",
                )

        with st.expander(
            "¿Qué es exactamente el XEB score? (fórmula y comparación con Google)",
            icon=":material/calculate:",
        ):
            st.markdown("**La fórmula (linear XEB fidelity):**")
            st.latex(r"F_{XEB} = 2^n \cdot \langle p_{ideal}(x) \rangle - 1")
            st.markdown(
                """
                - **n** = número de qubits (2ⁿ = total de bitstrings posibles).
                - **p_ideal(x)** = probabilidad que el simulador *perfecto, sin
                  ruido* le asigna a un bitstring `x` — se calcula con
                  `Statevector`, simulando el circuito exactamente (sin medir de
                  verdad, solo las amplitudes).
                - **⟨p_ideal(x)⟩** = el promedio de esa probabilidad ideal,
                  evaluado sobre los bitstrings que *realmente salieron* al medir
                  el experimento.

                **Por qué 0 = ruido y 1 = perfecto:** si el experimento es puro
                ruido, las muestras caen uniformemente entre los 2ⁿ bitstrings
                posibles y el promedio de p_ideal(x) converge a 1/2ⁿ — metido en
                la fórmula da 2ⁿ·(1/2ⁿ)−1 = **0**. Si el experimento reproduce
                fielmente la física del circuito, tiendes a caer más veces en los
                bitstrings que la teoría dice que son más probables, y el
                promedio converge a 2/2ⁿ (estadística de Porter-Thomas) — da
                2ⁿ·(2/2ⁿ)−1 = **1**.

                ---

                **¿Es la fórmula "completa"? No exactamente — es la variante
                *lineal*.** El concepto de cross-entropy benchmarking nace de la
                entropía cruzada clásica entre dos distribuciones de probabilidad:
                """
            )
            st.latex(r"H(P, Q) = -\sum_x P(x) \log Q(x)")
            st.markdown(
                """
                La formulación original (Boixo et al., *"Characterizing quantum
                supremacy in near-term devices"*, 2018) compara la distribución
                observada, la ideal y la uniforme usando **logaritmos** — a veces
                llamada *log-XEB*. La fórmula que usa este proyecto sustituye el
                logaritmo por una relación lineal, precisamente porque es más
                barata de calcular y tiene menor varianza estadística en la
                práctica — bajo las condiciones típicas del experimento (la misma
                estadística de Porter-Thomas de arriba), ambas versiones
                convergen al mismo resultado esperado. No es una simplificación
                "de andar por casa": es la misma variante lineal que usó Google
                en Sycamore, por las mismas razones prácticas.

                ---

                **¿Es lo que usó Google?** Sí — es la misma métrica del
                experimento de "supremacía cuántica" de Google con su procesador
                **Sycamore**, 53 qubits (Arute et al., *Nature* 2019). Dos
                diferencias importantes con lo que hace este proyecto:

                - **Propósito distinto.** Google buscaba demostrar que ningún
                  superordenador clásico podía replicar el muestreo de su
                  circuito en tiempo razonable ("supremacía computacional" — con
                  la consiguiente polémica de IBM sobre si de verdad era
                  irreplicable). Aquí usamos la misma métrica con un objetivo más
                  modesto: evidencia de que el ruido observado no se pudo fingir
                  barato — la base de una fuente de aleatoriedad auditable. **No**
                  buscamos demostrar ventaja computacional, y tampoco es
                  "certificación criptográfica completa": es evidencia de calidad
                  de muestreo, ni más ni menos.
                - **Escala distinta, a propósito.** Google necesitaba que su
                  circuito fuera imposible de simular exactamente — con 53
                  qubits ni siquiera calculaban el vector de estado completo.
                  Aquí nos quedamos en 15-25 qubits *a propósito*, porque
                  necesitamos poder simular la distribución ideal nosotros
                  mismos para calcular el XEB exacto, sin depender de
                  infraestructura de supercomputación — el acceso a hardware
                  cuántico real durante un hackathon es limitado y compartido con
                  otros equipos, así que todo el desarrollo debe poder validarse
                  en simulador.
                """
            )

        # -----------------------------------------------------------------
        # Paso 4 — por qué importa la profundidad
        # -----------------------------------------------------------------
        with st.expander(
            "¿Por qué importa la profundidad? (barrido de profundidad)",
            icon=":material/layers:",
        ):
            st.markdown(
                "Un circuito necesita suficientes capas de entrelazamiento para que "
                "su distribución de salida se parezca a la de un estado realmente "
                "aleatorio (estadística de Porter-Thomas). Con pocas capas, el XEB "
                "score de un circuito **ideal** (sin ruido) sale sistemáticamente "
                "por encima de 1, no por casualidad estadística — es un efecto de "
                "\"mezclado\" insuficiente, no un error de cálculo. Pruébalo tú "
                "mismo con el botón de abajo."
            )
            sweep_clicked = st.button(
                "Ejecutar barrido de profundidad (mismo nº de qubits)",
                icon=":material/timeline:",
            )
            if sweep_clicked:
                depths_to_try = [4, 8, 12, 16, 20, 24, 30]
                with st.spinner("Ejecutando un circuito ideal para cada profundidad..."):
                    try:
                        sweep_payload = run_depth_sweep_isolated(
                            num_qubits=min(num_qubits, 12),
                            depths=depths_to_try,
                            shots=shots,
                            seed=int(seed),
                        )
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"Fallo al ejecutar el barrido: {exc}")
                        sweep_payload = None
                if sweep_payload is not None:
                    st.session_state["sweep"] = sweep_payload

            sweep = st.session_state.get("sweep")
            if sweep:
                line_fig = go.Figure()
                line_fig.add_trace(
                    go.Scatter(
                        x=sweep["depths"], y=sweep["scores"], mode="lines+markers", name="XEB score"
                    )
                )
                line_fig.add_hline(
                    y=1.0, line_dash="dash", line_color="gray", annotation_text="ideal = 1.0"
                )
                line_fig.update_layout(
                    xaxis_title="Profundidad (nº de capas)",
                    yaxis_title="XEB score",
                    height=350,
                )
                st.plotly_chart(line_fig, width='stretch')

# =======================================================================
# BLOQUE 2 — DRBG (HMAC_DRBG) + gestión de semillas
# =======================================================================
with tab_b2:
    st.header("Bloque 2 — DRBG (HMAC_DRBG) + gestión de semillas", icon=":material/vpn_key:")
    st.caption(
        "Convierte el resultado validado por XEB del Bloque 1 en una semilla "
        "reutilizable, y la expande en el volumen de ruido que "
        "necesitarán los módulos de IA, sin volver a tocar el circuito "
        "cuántico por cada bit."
    )

    with st.expander("¿Qué estoy viendo en esta sección?", icon=":material/lightbulb:"):
        st.markdown(
            """
            El Bloque 1 da un puñado de bits genuinamente aleatorios,
            pero carísimos de producir — cada bit nuevo exigiría ejecutar
            otro circuito cuántico. Aquí se resuelve ese problema:

            1. **Validar una semilla**: se toman los bitstrings
               observados en el Bloque 1 y, si su XEB score pasa el
               control de calidad, se convierten en 512 bits de
               entropía — la "semilla validada por XEB". No confundir con la
               *semilla del circuito* del Bloque 1 (esa decide qué
               circuito se ejecuta; esta otra es el resultado de
               ejecutarlo).
            2. **Reserva cifrada**: esa semilla se guarda cifrada en
               disco junto con su metadata — nunca en texto plano.
            3. **Consumir y expandir**: al gastar una semilla (una sola
               vez, nunca se reutiliza) se siembra un DRBG (generador
               determinista de bits) que la expande en el volumen de
               ruido que haga falta.
            """
        )

    # -------------------------------------------------------------
    # Paso 1 — validar una semilla (requiere un resultado del Bloque 1)
    # -------------------------------------------------------------
    st.subheader(
        "1. Validar una semilla desde el resultado del Bloque 1",
        icon=":material/verified:",
    )

    payload = st.session_state.get("payload")
    if payload is None:
        st.info(
            "Genera y ejecuta un circuito en el Bloque 1 para poder "
            "validar una semilla a partir de ese resultado. La "
            "reserva de abajo funciona igualmente sin eso.",
            icon=":material/scatter_plot:",
        )
    else:
        num_qubits, depth, shots, seed = st.session_state["payload_params"]
        xeb_score = payload["xeb_score"]
        in_range = 0.5 <= xeb_score <= 1.5
        col_status, col_button = st.columns([2, 1])
        with col_status:
            if in_range:
                st.caption(
                    f"XEB score del último resultado: **{xeb_score:.3f}** — "
                    "dentro del rango aceptable [0.5, 1.5], se puede validar."
                )
            else:
                st.caption(
                    f"XEB score del último resultado: **{xeb_score:.3f}** — "
                    "**fuera** del rango aceptable [0.5, 1.5], no se puede "
                    "validar (prueba a subir la profundidad en el Bloque 1)."
                )
        with col_button:
            validate_clicked = st.button(
                "Validar semilla",
                icon=":material/lock:",
                width='stretch',
                disabled=not in_range,
            )

        if validate_clicked:
            try:
                xeb_seed = extract_xeb_validated_seed(
                    counts=payload["counts"],
                    xeb_score=xeb_score,
                    num_qubits=num_qubits,
                    depth=depth,
                    backend_name="aer_simulator",
                    circuit_seed_source=payload["seed_source"],
                )
                SeedStore().save(xeb_seed)
                st.success(
                    f"Semilla validada por XEB y guardada en la reserva (cifrada) "
                    f"— id `{xeb_seed.id[:8]}…`, {xeb_seed.num_bits} bits.",
                    icon=":material/check_circle:",
                )
            except SeedExtractionError as exc:
                st.error(f"No se pudo validar: {exc}", icon=":material/error:")

    # -------------------------------------------------------------
    # Paso 2 — reserva de semillas (siempre visible, no depende de
    # haber generado nada nuevo en el Bloque 1 en esta sesión).
    # -------------------------------------------------------------
    st.subheader("2. Reserva de semillas (cifrada en disco)", icon=":material/database:")

    # Mensajes "flash": consumir/borrar fuerza un st.rerun() para que la
    # tabla de abajo refleje el nuevo estado al instante (sin este
    # truco, la tabla ya se habría dibujado con el estado viejo antes de
    # que el botón pulsado llegara a ejecutarse).
    if "consume_result_msg" in st.session_state:
        st.success(st.session_state.pop("consume_result_msg"), icon=":material/check_circle:")
    if "delete_result_msg" in st.session_state:
        st.info(st.session_state.pop("delete_result_msg"), icon=":material/delete:")

    store = SeedStore()
    seeds_meta = sorted(store.list_metadata(), key=lambda m: m["created_at"], reverse=True)

    if not seeds_meta:
        st.info("Todavía no hay semillas en la reserva.", icon=":material/database:")
    else:
        _ROW_WIDTHS = [2, 1, 1, 1, 1, 2, 1.3, 0.8]
        header_cols = st.columns(_ROW_WIDTHS)
        for label, col in zip(
            ["ID", "Bits", "XEB", "Qubits", "Capas", "Creada", "Estado", ""], header_cols
        ):
            col.markdown(f"**{label}**")

        for m in seeds_meta:
            row = st.columns(_ROW_WIDTHS)
            row[0].text(m["id"][:8] + "…")
            row[1].text(str(m["num_bits"]))
            row[2].text(f"{m['xeb_score']:.3f}")
            row[3].text(str(m["num_qubits"]))
            row[4].text(str(m["depth"]))
            row[5].text(m["created_at"][:19])
            with row[6]:
                if m["consumed"]:
                    st.badge("Gastada", icon=":material/check:", color="gray")
                else:
                    st.badge("Disponible", icon=":material/bolt:", color="green")
            if row[7].button(
                "",
                icon=":material/delete:",
                key=f"delete_{m['id']}",
                help="Borrar esta semilla permanentemente",
            ):
                store.delete(m["id"])
                st.session_state["delete_result_msg"] = (
                    f"Semilla `{m['id'][:8]}…` borrada de la reserva."
                )
                st.rerun()

        # -----------------------------------------------------------
        # Paso 3 — consumir una semilla y expandirla con el DRBG
        # -----------------------------------------------------------
        st.subheader("3. Consumir una semilla y generar ruido", icon=":material/bolt:")

        with st.expander(
            "¿Qué es HMAC_DRBG y cómo expande la semilla?",
            icon=":material/functions:",
        ):
            st.markdown(
                """
                **Qué es un DRBG.** Un *Deterministic Random Bit
                Generator* toma una semilla de entropía real — aquí, los
                512 bits validados por XEB en el Bloque 2 — y la expande en un
                flujo de bits mucho más largo que es determinista (la
                misma semilla siempre da el mismo flujo) pero
                computacionalmente indistinguible de aleatorio genuino
                para cualquiera que no conozca la semilla. Es la misma
                idea que "sembrar" un generador de números aleatorios de
                software normal, con garantías criptográficas mucho más
                fuertes detrás.

                **Por qué HMAC.** `HMAC_DRBG` es uno de los tres
                algoritmos estandarizados en NIST SP 800-90A (junto a
                `Hash_DRBG` y `CTR_DRBG`). Usa HMAC — la misma primitiva
                que securiza tokens JWT y APIs — como motor interno, algo
                corto, muy bien especificado y que no exige reimplementar
                nada más allá de HMAC-SHA-256 (ya en la librería estándar
                de Python).

                **El mecanismo, paso a paso.** El DRBG mantiene un estado
                interno de dos valores de 256 bits, `K` (clave) y `V`
                (valor):
                """
            )
            st.code(
                "Update(seed_material):\n"
                "    K = HMAC(K, V || 0x00 || seed_material)\n"
                "    V = HMAC(K, V)\n"
                "    si seed_material no es nulo:\n"
                "        K = HMAC(K, V || 0x01 || seed_material)\n"
                "        V = HMAC(K, V)\n"
                "\n"
                "Instantiate(semilla):  # al validar/cargar la semilla\n"
                "    K, V = 0x00...00, 0x01...01\n"
                "    Update(semilla)\n"
                "\n"
                "Generate(n bytes):  # cada vez que se pide ruido\n"
                "    salida = \"\"\n"
                "    mientras len(salida) < n:\n"
                "        V = HMAC(K, V)\n"
                "        salida += V\n"
                "    Update(nulo)  # revuelve el estado, nunca repite\n"
                "    devolver salida[:n]",
                language="text",
            )
            st.markdown(
                """
                Cada llamada a `Generate` primero "exprime" el estado
                repitiendo `V = HMAC(K, V)` hasta juntar los bytes
                pedidos, y al final vuelve a mezclar el estado (`Update`
                sin nueva entropía) — así la siguiente llamada nunca
                repite lo que ya salió, aunque la semilla original sea la
                misma.

                **Propiedades de seguridad relevantes:**
                - **Determinista y reproducible**: la misma semilla
                  siempre da el mismo flujo — cualquiera puede verificar
                  que el ruido usado en un experimento salió realmente de
                  una semilla validada por XEB concreta.
                - **Resistencia a "backtracking"**: aunque alguien
                  capturase el estado (`K`, `V`) en un momento dado, no
                  podría reconstruir el ruido generado en llamadas
                  *anteriores* — cada `Generate` destruye la posibilidad
                  de recuperar el pasado.
                - Bajo la seguridad de HMAC-SHA-256 (nadie la ha roto
                  hasta la fecha), el flujo de salida es
                  computacionalmente indistinguible de aleatorio genuino
                  para quien no conozca la semilla.

                **La expansión en números.** De los 512 bits validados por XEB
                (64 bytes) que cuesta producir un circuito cuántico
                completo, este DRBG puede generar terabytes de ruido
                determinista sin volver a tocar el hardware — es
                exactamente el "puente de volumen" que necesitará el
                Bloque 3: DP-SGD consume ruido nuevo en cada paso de
                descenso de gradiente, miles o millones de pasos por
                entrenamiento.
                """
            )

        unconsumed = [m for m in seeds_meta if not m["consumed"]]
        if not unconsumed:
            st.caption("Todas las semillas de la reserva ya están gastadas.")
        else:
            options = {f"{m['id'][:8]}… (XEB {m['xeb_score']:.3f})": m["id"] for m in unconsumed}
            selected_label = st.selectbox(
                "Elige una semilla no consumida", options=list(options)
            )
            num_noise_bytes = st.select_slider(
                "Bytes de ruido a generar", options=[64, 256, 1024, 4096], value=256
            )
            consume_clicked = st.button("Consumir y generar ruido", icon=":material/bolt:")

            if consume_clicked:
                seed_id = options[selected_label]
                try:
                    bits = store.consume(seed_id)
                    drbg = HmacDrbg(entropy=bits)
                    noise = drbg.generate(num_noise_bytes)
                    st.session_state["last_noise"] = noise
                    st.session_state["consume_result_msg"] = (
                        f"Semilla `{seed_id[:8]}…` consumida (marcada como "
                        f"gastada, no se puede volver a usar). Generados "
                        f"{len(noise) * 8} bits de ruido."
                    )
                    st.rerun()
                except SeedAlreadyConsumedError:
                    st.error(
                        "Esa semilla ya se había consumido en otra "
                        "ejecución — nunca se reutiliza.",
                        icon=":material/error:",
                    )

        # El último ruido generado se muestra siempre que exista, incluso
        # si la semilla consumida era la última disponible (en ese caso
        # cae en la rama `if not unconsumed` de arriba, que no debe
        # impedir ver el resultado que se acaba de generar).
        noise = st.session_state.get("last_noise")
        if noise:
            st.code(noise[:64].hex(), language=None)
            st.caption(
                f"Primeros {min(64, len(noise))} bytes en hexadecimal "
                f"(de {len(noise)} generados)."
            )

            byte_fig = go.Figure(
                go.Histogram(x=list(noise), nbinsx=32, marker_color="#6C5CE7")
            )
            byte_fig.update_layout(
                title="Distribución de los valores de byte (0-255) generados",
                xaxis_title="Valor del byte",
                yaxis_title="Frecuencia",
                height=300,
                margin=dict(t=40, b=40),
            )
            st.plotly_chart(byte_fig, width='stretch')
            st.caption(
                "Una fuente de ruido sana debería repartirse de forma "
                "razonablemente uniforme entre 0 y 255 — sin picos "
                "marcados ni huecos sistemáticos."
            )

    # -------------------------------------------------------------
    # Paso 4 — validación estadística archivada (NIST SP 800-22 / STS)
    # -------------------------------------------------------------
    st.subheader(
        "4. Validación estadística — NIST SP 800-22 (STS)",
        icon=":material/fact_check:",
    )
    st.caption(
        "No es un paso en vivo: es el resultado de una corrida real ya "
        "hecha (ver `nist_sts_validation/` en el repo) con el software "
        "oficial de NIST sobre el ruido que expande este mismo DRBG."
    )

    nist_summary = _load_nist_sts_summary()
    if nist_summary is None:
        st.info(
            "Todavía no hay ninguna corrida de NIST STS archivada. Ver "
            "`nist_sts_validation/README.md` para generar una.",
            icon=":material/description:",
        )
    else:
        meta = nist_summary["metadata"]
        is_real = meta.get("is_real_hardware", False)

        if nist_summary["all_pass"]:
            st.success(
                f"{nist_summary['num_tests_ok']}/{nist_summary['num_tests']} "
                "tests de la suite NIST SP 800-22 pasan sobre el ruido "
                "expandido por este DRBG.",
                icon=":material/verified:",
            )
        else:
            st.warning(
                f"{nist_summary['num_tests_ok']}/{nist_summary['num_tests']} "
                "tests dentro del rango aceptable — ver el detalle abajo.",
                icon=":material/warning:",
            )

        col_backend, col_xeb, col_volume = st.columns(3)
        with col_backend:
            st.metric(
                "Backend usado",
                "Hardware real IBM" if is_real else "Simulador",
            )
            if is_real:
                st.caption(meta["backend_name"])
        with col_xeb:
            st.metric("XEB de la semilla", f"{meta['xeb_score']:.3f}")
        with col_volume:
            st.metric(
                "Volumen probado",
                f"{meta['drbg_sequences']} × {meta['bits_per_sequence']:,} bits",
            )

        public_seed_meta = meta.get("public_seed")
        if public_seed_meta:
            st.caption(
                f"Semilla del circuito derivada del bloque de Bitcoin "
                f"#{public_seed_meta['block_height']} "
                f"(hash `{public_seed_meta['block_hash'][:16]}…`) — "
                f"generado el {meta['generated_at'][:19].replace('T', ' ')} UTC."
            )

        with st.expander("Ver el detalle de los 15 tests", icon=":material/table_chart:"):
            _ROW_WIDTHS_NIST = [2.6, 1.1, 1, 1.6, 0.8]
            header_cols = st.columns(_ROW_WIDTHS_NIST)
            for label, col in zip(
                ["Test", "Pasan", "%", "p-valor unif. (mín)", ""], header_cols
            ):
                col.markdown(f"**{label}**")
            for row in nist_summary["rows"]:
                cols = st.columns(_ROW_WIDTHS_NIST)
                cols[0].text(row["test"])
                cols[1].text(f"{row['pass']}/{row['total']}")
                cols[2].text(f"{100 * row['pass'] / row['total']:.1f}%")
                cols[3].text(
                    f"{row['min_pvalue']:.6f}" if row["min_pvalue"] is not None else "—"
                )
                with cols[4]:
                    if row["ok"]:
                        st.badge("OK", icon=":material/check:", color="green")
                    else:
                        st.badge("!", color="orange")

        st.caption(
            "Corrida con el binario oficial de NIST (`sts-2.1.2`), no una "
            "reimplementación propia. Informe íntegro, script "
            "reproducible y cómo repetirlo con una semilla de hardware "
            "cuántico real en `nist_sts_validation/README.md`."
        )

# =======================================================================
# BLOQUE 3 — Randomized Smoothing: el ataque y la defensa
# =======================================================================
with tab_b3:
    st.header(
        "Bloque 3 — Randomized Smoothing: el ataque y la defensa",
        icon=":material/shield_person:",
    )
    st.caption(
        "Un clasificador de identidades al que se engaña con una "
        "perturbación adversaria dirigida — y que randomized smoothing "
        "defiende, consumiendo el ruido auditable del Bloque 2."
    )

    with st.expander("¿Qué estoy viendo en esta sección?", icon=":material/lightbulb:"):
        st.markdown(
            """
            Este bloque cierra el pipeline: usa el ruido generado en el
            Bloque 2 para defender un modelo de reconocimiento facial
            frente a un ataque adversario. Se construye en varios pasos:

            0. **El dataset**: la "base de datos de accesos autorizados"
               del escenario — 40 identidades, sin ninguna persona
               pública real (ver D9 en las decisiones del proyecto).
            1. **El modelo base**: un clasificador que reconoce esas 40
               identidades a partir de una foto.
            2. **El ataque**: una perturbación dirigida (mismo mecanismo
               que las gafas adversarias de Sharif et al., sin la parte
               física) que hace que el modelo confunda a una persona con
               otra.
            3. **La defensa**: randomized smoothing con el ruido
               auditable del Bloque 2, que neutraliza esa perturbación.

            El dataset y el escenario son deliberadamente ilustrativos —
            ninguna identidad es una persona pública real (ver D9).
            """
        )

    st.subheader("0. El dataset — AT&T/ORL Faces", icon=":material/dataset:")
    st.caption(
        "40 identidades (columnas), 10 fotos cada una (filas) — "
        "recogidas con consentimiento explícito, dominio público para "
        "investigación."
    )
    dataset_grid_png = _cached_dataset_grid_png()
    st.image(dataset_grid_png, width='stretch')

    # -------------------------------------------------------------
    # Paso 1 — el modelo base
    # -------------------------------------------------------------
    st.subheader("1. El modelo base", icon=":material/psychology:")
    st.caption(
        "Extractor de embeddings preentrenado (FaceNet, congelado) + una "
        "capa de clasificación pequeña entrenada sobre las 40 "
        "identidades — la 'base de datos de accesos autorizados'."
    )

    dp_model, dp_test_accuracy = _cached_trained_model()
    st.metric("Precisión en el conjunto de test", f"{dp_test_accuracy:.1%}")

    dp_images, dp_labels = _cached_faces_dataset()

    st.markdown("**Elige una foto para clasificar:**")
    col_pick_id, col_pick_sample = st.columns(2)
    with col_pick_id:
        picked_identity = st.selectbox(
            "Identidad",
            options=list(range(40)),
            format_func=lambda i: f"Identidad #{i}",
            key="dp_picked_identity",
        )
    with col_pick_sample:
        picked_sample = st.selectbox(
            "Foto de esa identidad",
            options=list(range(10)),
            format_func=lambda i: f"Foto {i + 1} de 10",
            key="dp_picked_sample",
        )

    picked_indices = (dp_labels == picked_identity).nonzero(as_tuple=True)[0]
    picked_idx = picked_indices[picked_sample].item()
    picked_image = dp_images[picked_idx : picked_idx + 1]

    with torch.no_grad():
        picked_logits = dp_model(picked_image)
        picked_probs = torch.softmax(picked_logits, dim=1)
        picked_pred = picked_logits.argmax(dim=1).item()
        picked_confidence = picked_probs[0, picked_pred].item()

    col_picked_img, col_picked_pred = st.columns([1, 2])
    with col_picked_img:
        st.image(_face_tensor_to_png(picked_image), width=160)
    with col_picked_pred:
        st.metric("Predicción del modelo", f"Identidad #{picked_pred}")
        st.caption(f"Confianza: {picked_confidence:.1%}")
        if picked_pred == picked_identity:
            st.success(
                "Clasificación correcta — el modelo reconoce a esta identidad.",
                icon=":material/check_circle:",
            )
        else:
            st.error(
                "El modelo ya se equivoca sin ningún ataque.",
                icon=":material/cancel:",
            )

    # -------------------------------------------------------------
    # Paso 2 — el ataque: infectando la foto
    # -------------------------------------------------------------
    st.subheader("2. El ataque — infectando la foto", icon=":material/bug_report:")
    st.markdown(
        "Vamos a perturbar la foto seleccionada para que el modelo la "
        "confunda con **otra identidad concreta** — sin cambiar visualmente "
        "quién es la persona a simple vista. El mecanismo es "
        "**PGD dirigido** (*Projected Gradient Descent*): en cada paso se "
        "calcula el gradiente de la pérdida del modelo respecto a la "
        "imagen (usando la identidad *objetivo* como si fuera la "
        "correcta) y se mueve la imagen un poquito en esa dirección — "
        "repitiendo muchas veces, acotando siempre cuánto puede cambiar "
        "cada píxel. Es el mismo mecanismo que las gafas adversarias de "
        "Sharif et al., sin la parte física de imprimir nada."
    )

    other_identities = [i for i in range(40) if i != picked_identity]
    target_identity = st.selectbox(
        "Identidad objetivo del ataque",
        options=other_identities,
        format_func=lambda i: f"Identidad #{i}",
    )
    attack_epsilon = st.slider(
        "Magnitud máxima de la perturbación (epsilon)",
        min_value=0.01,
        max_value=0.15,
        value=0.02,
        step=0.005,
        format="%.3f",
        help=(
            "Cuánto puede cambiar como máximo cada píxel respecto a la foto "
            "original. Verificado empíricamente: por debajo de ~0.01 el "
            "ataque falla a menudo; a partir de ~0.02 ya tiene éxito casi "
            "siempre y sigue siendo prácticamente imperceptible a simple "
            "vista — valores más altos solo hacen la perturbación más "
            "visible sin ganar mucha más fiabilidad."
        ),
    )
    attack_clicked = st.button("Infectar la foto", icon=":material/bug_report:", type="primary")

    if attack_clicked:
        from dp_smoothing.attack import pgd_targeted_attack

        with st.spinner("Generando la perturbación adversaria..."):
            attacked_image = pgd_targeted_attack(
                dp_model,
                picked_image,
                target_label=target_identity,
                epsilon=attack_epsilon,
                alpha=attack_epsilon / 10,
                steps=50,
            )
        st.session_state["dp_attacked_image"] = attacked_image
        st.session_state["dp_attacked_params"] = (picked_idx, target_identity, attack_epsilon)

    attacked_state = st.session_state.get("dp_attacked_image")
    attacked_params = st.session_state.get("dp_attacked_params")
    if attacked_state is not None and attacked_params is not None and attacked_params[0] == picked_idx:
        _, shown_target, shown_epsilon = attacked_params
        with torch.no_grad():
            attacked_logits = dp_model(attacked_state)
            attacked_probs = torch.softmax(attacked_logits, dim=1)
            attacked_pred = attacked_logits.argmax(dim=1).item()
            attacked_confidence = attacked_probs[0, attacked_pred].item()

        target_ref_idx = (dp_labels == shown_target).nonzero(as_tuple=True)[0][0].item()
        target_ref_image = dp_images[target_ref_idx : target_ref_idx + 1]

        # Distancia L2 REAL de la perturbación — no confundir con epsilon
        # (que solo acota el cambio máximo por píxel, norma L∞). Es la
        # misma unidad en la que se expresa el radio de robustez
        # certificado más abajo, así que hay que calcularla aquí para
        # poder comparar las dos cosas directamente en la interfaz.
        attack_perturbation = (attacked_state - picked_image).flatten()
        attack_l2_distance = torch.linalg.norm(attack_perturbation, ord=2).item()
        st.session_state["dp_attack_l2_distance"] = attack_l2_distance

        noise_style = st.radio(
            "Estilo del patrón de ruido (columna 2 de abajo)",
            options=["Con color (inferno)", "Escala de grises"],
            horizontal=True,
            key="dp_noise_style",
        )
        noise_colormap = noise_style.startswith("Con color")

        col_orig, col_noise, col_attacked, col_target = st.columns(4)
        with col_orig:
            _render_centered_panel(
                "Antes (original)",
                _face_tensor_to_png(picked_image),
                f"Predicción: Identidad #{picked_pred} ({picked_confidence:.1%})",
            )
        with col_noise:
            _render_centered_panel(
                "Patrón de ruido",
                _diff_tensor_to_png(picked_image, attacked_state, colormap=noise_colormap),
                f"|después − antes|, normalizado (≤ epsilon={shown_epsilon:.3f} por píxel, "
                f"distancia total L2 = {attack_l2_distance:.3f})",
            )

        st.caption(
            f":material/straighten: **Distancia real del ataque (norma L2): "
            f"{attack_l2_distance:.3f}.** Epsilon ({shown_epsilon:.3f}) solo acota "
            "cuánto puede moverse UN píxel — la distancia L2 mide el cambio total "
            "sumando los 4096 píxeles a la vez, y es la misma unidad en la que se "
            "expresa el radio de robustez certificado más abajo. Un ataque puede "
            "parecer imperceptible a simple vista y aun así tener una distancia "
            "L2 grande, si toca muchos píxeles a la vez un poquito cada uno — "
            "que es justo lo que pasa aquí."
        )
        with col_attacked:
            _render_centered_panel(
                "Después (infectada)",
                _face_tensor_to_png(attacked_state),
                f"Predicción: Identidad #{attacked_pred} ({attacked_confidence:.1%})",
            )
        with col_target:
            _render_centered_panel(
                f"Identidad objetivo #{shown_target}",
                _face_tensor_to_png(target_ref_image),
                "Foto real de la identidad que el ataque persigue",
            )

        if attacked_pred == shown_target:
            st.error(
                f"Ataque exitoso: la misma cara ahora se clasifica como "
                f"**Identidad #{attacked_pred}** en vez de "
                f"**Identidad #{picked_identity}** — con epsilon={shown_epsilon:.2f}, "
                "un cambio que a simple vista sigue siendo la misma persona.",
                icon=":material/dangerous:",
            )
        else:
            st.warning(
                f"El ataque no alcanzó la identidad objetivo (#{shown_target}) esta "
                f"vez — quedó en #{attacked_pred}. Prueba a subir epsilon.",
                icon=":material/warning:",
            )

        # -------------------------------------------------------------
        # Paso 3 — la defensa: randomized smoothing
        # -------------------------------------------------------------
        st.subheader("3. La defensa — randomized smoothing", icon=":material/shield:")
        st.markdown(
            "Defendemos la foto infectada votando entre muchas copias con "
            "ruido Gaussiano añadido. Ese ruido **no es genérico**: sale del "
            "DRBG del Bloque 2, sembrado con una semilla validada por XEB."
        )

        demo_mode_label = st.radio(
            "Modo de esta demostración",
            options=[
                "🎭 Ensayo — semilla nueva en simulador, no toca la reserva",
                "🔴 Real — consume una semilla de hardware cuántico de la reserva",
            ],
            index=0,
            key="dp_demo_mode",
            help=(
                "La reserva tiene un número limitado de semillas validadas "
                "en hardware real de IBM (ver seed_pool/README.md) — cada "
                "clic en 'Defender' en modo Real gasta una, sin poder "
                "recuperarla. Usa Ensayo para practicar todo lo que haga "
                "falta antes de la presentación real; cambia a Real solo "
                "para la presentación en sí."
            ),
        )
        demo_mode_real = demo_mode_label.startswith("🔴")
        if demo_mode_real:
            st.error(
                "🔴 **MODO REAL** — el próximo clic en \"Defender\" consumirá, "
                "de forma permanente, una semilla real de la reserva de "
                "hardware cuántico.",
                icon=":material/warning:",
            )
        else:
            st.success(
                "🎭 **MODO ENSAYO** — cada clic genera una semilla nueva en "
                "simulador ideal (todavía validada por XEB, mismo mecanismo "
                "de extracción), sin tocar ni consumir la reserva de "
                "hardware real. Ensaya todas las veces que quieras.",
                icon=":material/theater_comedy:",
            )

        if "dp_inference_log_msg" in st.session_state:
            _kind, _msg = st.session_state.pop("dp_inference_log_msg")
            getattr(st, _kind)(_msg, icon=":material/receipt_long:")

        if "dp_noise_result_msg" in st.session_state:
            st.success(
                st.session_state.pop("dp_noise_result_msg"), icon=":material/check_circle:"
            )

        defense_store = SeedStore()
        defense_seeds_meta = sorted(
            defense_store.list_metadata(), key=lambda m: m["created_at"], reverse=True
        )
        # El modo Real solo ofrece semillas de hardware de IBM: el botón
        # "Validar semilla" del Bloque 2 guarda semillas de simulador en la
        # misma reserva, y no deben poder consumirse como "hardware real".
        defense_unconsumed = [
            m for m in defense_seeds_meta
            if not m["consumed"] and str(m.get("backend_name", "")).startswith("ibm_")
        ]

        defense_selected_seed_id = None
        defense_ready = True
        if demo_mode_real:
            if not defense_unconsumed:
                st.info(
                    "No hay semillas de hardware real de IBM disponibles en la "
                    "reserva para generar el ruido de defensa. Genera un lote "
                    "con seed_pool/generate_pool.py, o cambia a modo Ensayo.",
                    icon=":material/vpn_key:",
                )
                defense_ready = False
            else:
                # Orden fijo de consumo (D26): siempre la siguiente semilla
                # en el orden en que se generaron. El operador no elige cuál
                # usar para cada foto; el auditor comprueba que no se salta
                # ninguna.
                next_seed = next_seed_in_order(defense_store)
                if next_seed is None:
                    st.info(
                        "No hay semillas de hardware real con registro de "
                        "auditoría (TSA + Rekor) disponibles. Genera un lote "
                        "con seed_pool/generate_pool.py, o cambia a modo Ensayo.",
                        icon=":material/vpn_key:",
                    )
                    defense_ready = False
                else:
                    defense_selected_seed_id = next_seed["id"]
                    st.caption(
                        f"Semilla que se consumirá: `{next_seed['id'][:8]}…` · "
                        f"{next_seed['backend_name']} · XEB {next_seed['xeb_score']:.3f} · "
                        f"auditable (TSA + Rekor). Es la siguiente en orden fijo: "
                        f"quedan {len(defense_unconsumed)}."
                    )

        if defense_ready:
            col_sigma, col_samples = st.columns(2)
            with col_sigma:
                defense_sigma = st.slider(
                    "Sigma del ruido Gaussiano",
                    min_value=0.01,
                    max_value=0.10,
                    value=0.045,
                    step=0.005,
                    format="%.3f",
                    help=(
                        "Verificado empíricamente con epsilon=0.02 de ataque: "
                        "por debajo de ~0.04 el ataque sigue funcionando pese al "
                        "ruido; por encima de ~0.06 el ruido ya rompe también la "
                        "clasificación de fotos limpias, sin haber ataque de por "
                        "medio. La ventana útil es estrecha."
                    ),
                )
            with col_samples:
                defense_num_samples = st.select_slider(
                    "Copias a votar", options=[50, 100, 200, 300], value=200
                )

            if defense_sigma <= 0.02:
                st.caption(
                    ":material/vpn_key: Sigma casi al mínimo — así es como se "
                    "ve el **Caso 2 del Resumen**: un insider que sustituye la "
                    "semilla validada por XEB por una de entropía degradada. El "
                    "código de defensa corre exactamente igual, solo que ya "
                    "no protege."
                )

            defend_clicked = st.button(
                "Defender con randomized smoothing", icon=":material/shield:", type="primary"
            )

            if defend_clicked:
                if demo_mode_real:
                    defense_seed_id = defense_selected_seed_id
                    defense_seed_meta = next(
                        m for m in defense_unconsumed if m["id"] == defense_seed_id
                    )
                    spinner_msg = (
                        f"Consumiendo la semilla `{defense_seed_id[:8]}…` y "
                        f"votando entre {defense_num_samples} copias ruidosas..."
                    )
                else:
                    spinner_msg = (
                        "Generando una semilla de ensayo en simulador ideal "
                        f"y votando entre {defense_num_samples} copias ruidosas..."
                    )

                with st.spinner(spinner_msg):
                    if demo_mode_real:
                        defense_bits = defense_store.consume(defense_seed_id)
                    else:
                        # Semilla de ensayo: mismo mecanismo de validación
                        # por XEB que el resto del pipeline (Bloque 1 +
                        # extract_xeb_validated_seed), pero contra
                        # AerSimulator ideal y sin pasar por SeedStore — no
                        # se persiste ni se cuenta contra la reserva real
                        # (ver la 8ª revisión externa: "modo ensayo" pedido
                        # explícitamente para dejar de gastar la reserva en
                        # cada práctica). Con shots=2000 el XEB de un
                        # circuito ideal (sin ruido) tiene varianza
                        # suficiente como para caer fuera de [0.5, 1.5] de
                        # vez en cuando (visto en la práctica: 1.958 en una
                        # corrida) — reintentar con una semilla de circuito
                        # nueva es correcto aquí, a diferencia de la
                        # reserva real (D18): esta semilla nunca se
                        # persiste ni se cuenta como evidencia de nada, es
                        # puro material de ensayo desechable.
                        rehearsal_seed = None
                        for _ in range(5):
                            rehearsal_circuit_seed = secrets.randbelow(2**31 - 1)
                            rehearsal_result = run_experiment_isolated(
                                num_qubits=8, depth=16, shots=2000,
                                seed=rehearsal_circuit_seed, seed_source="manual",
                            )
                            try:
                                rehearsal_seed = extract_xeb_validated_seed(
                                    counts=rehearsal_result["counts"],
                                    xeb_score=rehearsal_result["xeb_score"],
                                    num_qubits=8,
                                    depth=16,
                                    backend_name="aer_simulator (modo ensayo, no persistida)",
                                    circuit_seed_source="manual",
                                )
                                break
                            except SeedExtractionError:
                                continue
                        if rehearsal_seed is None:
                            st.error(
                                "No se pudo generar una semilla de ensayo "
                                "válida tras varios intentos (XEB fuera de "
                                "rango repetidamente) — pulsa \"Defender\" "
                                "de nuevo.",
                                icon=":material/error:",
                            )
                            st.stop()
                        defense_seed_id = rehearsal_seed.id
                        defense_seed_meta = {
                            "id": rehearsal_seed.id,
                            "xeb_score": rehearsal_seed.xeb_score,
                            "created_at": rehearsal_seed.created_at,
                        }
                        defense_bits = rehearsal_seed.bits

                    defense_drbg = HmacDrbg(entropy=defense_bits)
                    # Huella del ruido exacto que se usa (D26).
                    hashing_drbg = HashingDrbg(defense_drbg.generate)
                    smoothing_result = randomized_smoothing_predict(
                        dp_model,
                        attacked_state,
                        hashing_drbg.generate,
                        sigma=defense_sigma,
                        num_samples=defense_num_samples,
                        num_examples=1,
                    )
                    if demo_mode_real:
                        st.session_state["dp_inference_log_msg"] = _record_inference(
                            dp_model, attacked_state, defense_seed_id, defense_seed_meta,
                            defense_store, smoothing_result, hashing_drbg,
                            defense_sigma, defense_num_samples,
                        )
                st.session_state["dp_smoothing_result"] = smoothing_result
                st.session_state["dp_smoothing_seed_meta"] = defense_seed_meta
                st.session_state["dp_smoothing_params"] = (
                    picked_idx,
                    defense_seed_id,
                    defense_sigma,
                    defense_num_samples,
                )
                # Se guarda para poder expandir el mismo material de semilla
                # más adelante (radio certificado, ataque adaptativo) sin
                # consumir una segunda semilla de la reserva — coherente
                # con D5: una semilla validada por XEB se expande con el
                # DRBG tanto como haga falta.
                st.session_state["dp_smoothing_seed_bits"] = defense_bits
                st.session_state["dp_smoothing_demo_mode_real"] = demo_mode_real
                st.session_state["dp_certify_result"] = None
                st.session_state["dp_eot_result"] = None
                st.session_state["dp_noise_result_msg"] = (
                    f"Semilla real `{defense_seed_id[:8]}…` consumida "
                    "(marcada como gastada) para generar el ruido de "
                    "defensa."
                    if demo_mode_real
                    else
                    f"Semilla de ensayo `{defense_seed_id[:8]}…` generada en "
                    "simulador (no persistida, no cuenta contra la reserva "
                    "real) para generar el ruido de defensa."
                )
                st.rerun()

        smoothing_result = st.session_state.get("dp_smoothing_result")
        smoothing_seed_meta = st.session_state.get("dp_smoothing_seed_meta")
        smoothing_params = st.session_state.get("dp_smoothing_params")
        if (
            smoothing_result is not None
            and smoothing_params is not None
            and smoothing_params[0] == picked_idx
        ):
            _, used_seed_id, used_sigma, used_num_samples = smoothing_params
            used_mode_real = st.session_state.get("dp_smoothing_demo_mode_real", True)

            if used_mode_real:
                st.info(
                    f"Semilla validada por XEB usada: `{used_seed_id[:8]}…` "
                    f"(XEB score {smoothing_seed_meta['xeb_score']:.3f}, validada por XEB "
                    f"el {smoothing_seed_meta['created_at'][:19]}) — de la "
                    "reserva de hardware real, ya consumida — sembró el "
                    f"DRBG del Bloque 2 que generó el ruido de las "
                    f"{used_num_samples} copias.",
                    icon=":material/vpn_key:",
                )
            else:
                st.warning(
                    f"🎭 Semilla de **ensayo** usada: `{used_seed_id[:8]}…` "
                    f"(XEB score {smoothing_seed_meta['xeb_score']:.3f}, "
                    "simulador ideal, no persistida ni consumida de la "
                    "reserva real) — sembró el DRBG del Bloque 2 que generó "
                    f"el ruido de las {used_num_samples} copias.",
                    icon=":material/theater_comedy:",
                )

            col_noisy_example, col_votes = st.columns([1, 2])
            with col_noisy_example:
                _render_centered_panel(
                    "Copia ruidosa (ejemplo)",
                    _face_tensor_to_png(smoothing_result.example_noisy_images[0]),
                    f"sigma={used_sigma:.3f}",
                )
            with col_votes:
                sorted_votes = sorted(
                    smoothing_result.votes_per_label.items(), key=lambda kv: -kv[1]
                )[:8]
                votes_fig = go.Figure(
                    go.Bar(
                        x=[f"#{label}" for label, _ in sorted_votes],
                        y=[count for _, count in sorted_votes],
                        marker_color=[
                            "#2ECC71" if label == smoothing_result.winning_label else "#6C5CE7"
                            for label, _ in sorted_votes
                        ],
                    )
                )
                votes_fig.update_layout(
                    title=f"Votos por identidad (de {smoothing_result.num_samples} copias)",
                    xaxis_title="Identidad",
                    yaxis_title="Votos",
                    # Sin esto, Plotly interpreta "#0"/"#21" como números y
                    # las coloca en una escala continua con huecos enormes
                    # — mismo bug que el histograma del Bloque 1.
                    xaxis_type="category",
                    height=280,
                    margin=dict(t=40, b=40),
                )
                st.plotly_chart(votes_fig, width='stretch')

            if smoothing_result.winning_label == picked_identity:
                st.success(
                    f"Defensa exitosa: el voto mayoritario "
                    f"({smoothing_result.winning_votes}/{smoothing_result.num_samples}) "
                    f"vuelve a ser **Identidad #{picked_identity}** — la correcta — "
                    "pese a que la foto seguía infectada.",
                    icon=":material/shield:",
                )
            elif smoothing_result.winning_label == shown_target:
                st.error(
                    f"El ataque sigue funcionando pese al ruido: el voto "
                    f"mayoritario sigue siendo la identidad objetivo del "
                    f"atacante (#{shown_target}). Prueba a subir sigma.",
                    icon=":material/gpp_bad:",
                )
            else:
                st.warning(
                    f"El ruido rompe el ataque, pero el voto mayoritario "
                    f"(#{smoothing_result.winning_label}) tampoco es la "
                    "identidad correcta — prueba a bajar sigma (puede que el "
                    "ruido ya esté degradando la clasificación por sí solo).",
                    icon=":material/gpp_maybe:",
                )

            st.divider()
            st.markdown("##### Radio de robustez L2 certificado (Cohen et al.)")
            st.caption(
                "El voto de arriba es evidencia empírica, no una garantía "
                "formal. Este botón corre el procedimiento CERTIFY de Cohen "
                "et al. (2019): una tanda de muestras para elegir la clase y "
                "otra, más grande, para acotar con confianza estadística la "
                "probabilidad de que el modelo la prediga bajo ruido — y de "
                "ahí sale un radio L2 dentro del cual la predicción está "
                "garantizada. Usa mucho más muestras que el voto rápido de "
                "arriba, así que tarda más (~20-25s)."
            )
            st.info(
                "**Cada vez que pulsas este botón se calcula un número "
                "nuevo, en este momento, para la foto que hayas elegido "
                "arriba** — no es un valor fijo copiado de ningún informe ni "
                "de un barrido anterior. Cambia de foto o de sigma y verás "
                "que el radio cambia también; puedes verificarlo en vivo "
                "con cualquier foto del dataset.",
                icon=":material/replay:",
            )
            certify_clicked = st.button(
                "Calcular radio certificado (~1100 muestras, más lento)",
                icon=":material/verified:",
            )
            if certify_clicked:
                certify_seed_bits = st.session_state["dp_smoothing_seed_bits"]
                certify_drbg = HmacDrbg(entropy=certify_seed_bits)
                with st.spinner(
                    "Corriendo CERTIFY: 100 muestras para elegir la clase + "
                    "1000 para acotar su probabilidad con 99.9% de "
                    "confianza — puede tardar ~20-25s..."
                ):
                    certify_result = certify_radius(
                        dp_model,
                        attacked_state,
                        certify_drbg.generate,
                        sigma=used_sigma,
                        n0=100,
                        n=1000,
                        alpha=0.001,
                    )
                st.session_state["dp_certify_result"] = certify_result
                st.rerun()

            certify_result = st.session_state.get("dp_certify_result")
            attack_l2_for_compare = st.session_state.get("dp_attack_l2_distance")
            if certify_result is not None:
                if certify_result.abstained:
                    st.warning(
                        f"**ABSTAIN**: con {certify_result.n} muestras no hay "
                        "evidencia suficiente (cota inferior de pA al "
                        f"{(1 - certify_result.alpha):.1%} de confianza = "
                        f"{certify_result.p_a_lower_bound:.3f}, por debajo de "
                        "1/2) para certificar ningún radio — no es que la "
                        "defensa haya fallado, es que con este sigma/número "
                        "de muestras no se puede garantizar nada formalmente.",
                        icon=":material/help:",
                    )
                else:
                    st.success(
                        f"Radio certificado: **{certify_result.radius:.4f}** "
                        "(norma L2, mismo espacio de píxeles [0,1]) para la "
                        f"clase **#{certify_result.predicted_label}**, con "
                        f"{(1 - certify_result.alpha):.1%} de confianza "
                        f"(cota de pA = {certify_result.p_a_lower_bound:.3f} "
                        f"sobre {certify_result.n_a}/{certify_result.n} "
                        "votos). Dentro de esa bola L2 alrededor de la "
                        "imagen, el modelo está garantizado a predecir "
                        "siempre esta misma clase.",
                        icon=":material/verified:",
                    )
                    if attack_l2_for_compare is not None:
                        if certify_result.radius >= attack_l2_for_compare:
                            st.success(
                                f"El ataque de arriba tenía una distancia real de "
                                f"**{attack_l2_for_compare:.4f}** — está DENTRO del "
                                f"radio certificado ({certify_result.radius:.4f}). "
                                "Este ataque concreto queda matemáticamente cubierto "
                                "por la garantía, no solo defendido empíricamente.",
                                icon=":material/military_tech:",
                            )
                        else:
                            st.warning(
                                f"El ataque de arriba tenía una distancia real de "
                                f"**{attack_l2_for_compare:.4f}** — sigue por FUERA "
                                f"del radio certificado ({certify_result.radius:.4f}). "
                                "La defensa puede seguir funcionando empíricamente "
                                "(ver el voto de arriba), pero este ataque concreto "
                                "todavía no está cubierto por la garantía matemática.",
                                icon=":material/gpp_maybe:",
                            )
                st.caption(
                    "Nota honesta: el número del radio no mejora por usar "
                    "randomness auditable frente a un buen CSPRNG — lo que "
                    "aporta la randomness auditable es que la procedencia "
                    "de este ruido es auditable, no el valor del radio en sí."
                )

            # ---------------------------------------------------------
            # Paso 3b — el ataque adaptativo: EOT-PGD
            # ---------------------------------------------------------
            st.divider()
            st.markdown("##### 3b. El ataque adaptativo — EOT-PGD")
            st.markdown(
                "El ataque del paso 2 optimizó la perturbación contra el "
                "modelo **sin ruido** — nunca tuvo en cuenta esta defensa al "
                "calcularse (ver 'Alcance real de la contribución' en "
                "`docs/project.md`). **EOT-PGD** (Athalye et al., 2018 — "
                "*Expectation over Transformation*, el mismo mecanismo que "
                "SmoothAdv, Salman et al., 2019) corrige eso: en cada paso "
                "promedia el gradiente sobre varias copias con ruido "
                "fresco, al mismo sigma que usa la defensa — optimiza la "
                "perturbación *sabiendo* que se va a votar sobre copias "
                "ruidosas, no contra la imagen limpia."
            )
            st.caption(
                "El atacante usa su propio ruido (`torch.randn`) para "
                "estimar el gradiente — no necesita adivinar ni conocer la "
                "semilla ni el estado del DRBG del defensor, solo sigma, "
                "que es público por diseño. Es exactamente el modelo de "
                "amenaza frente al que randomized smoothing certifica: un "
                "atacante que conoce el algoritmo por completo, pero no la "
                "semilla."
            )
            eot_clicked = st.button(
                "Lanzar el ataque adaptativo (EOT-PGD)",
                icon=":material/warning:",
            )
            if eot_clicked:
                from dp_smoothing.eot_attack import eot_pgd_targeted_attack

                with st.spinner(
                    "Optimizando la perturbación EOT-PGD (50 pasos, 16 "
                    "copias con ruido por paso) y votando de nuevo..."
                ):
                    eot_attacked_image = eot_pgd_targeted_attack(
                        dp_model,
                        picked_image,
                        target_label=shown_target,
                        sigma=used_sigma,
                        epsilon=shown_epsilon,
                        alpha=shown_epsilon / 10,
                        steps=50,
                        samples_per_step=16,
                    )
                    eot_l2 = torch.linalg.norm(
                        (eot_attacked_image - picked_image).flatten(), ord=2
                    ).item()
                    eot_bits = st.session_state["dp_smoothing_seed_bits"]
                    eot_drbg = HmacDrbg(
                        entropy=eot_bits, personalization=b"eot-adaptive-vote"
                    )
                    eot_vote = randomized_smoothing_predict(
                        dp_model,
                        eot_attacked_image,
                        eot_drbg.generate,
                        sigma=used_sigma,
                        num_samples=used_num_samples,
                        num_examples=0,
                    )
                st.session_state["dp_eot_result"] = {
                    "image": eot_attacked_image,
                    "l2": eot_l2,
                    "vote": eot_vote,
                }
                st.rerun()

            eot_state = st.session_state.get("dp_eot_result")
            if eot_state is not None:
                eot_vote = eot_state["vote"]
                col_eot_img, col_eot_votes = st.columns([1, 2])
                with col_eot_img:
                    _render_centered_panel(
                        "EOT-PGD (adaptativo)",
                        _face_tensor_to_png(eot_state["image"]),
                        f"L2={eot_state['l2']:.3f} (no adaptativo: "
                        f"{attack_l2_for_compare:.3f})"
                        if attack_l2_for_compare is not None
                        else f"L2={eot_state['l2']:.3f}",
                    )
                with col_eot_votes:
                    eot_sorted_votes = sorted(
                        eot_vote.votes_per_label.items(), key=lambda kv: -kv[1]
                    )[:8]
                    eot_fig = go.Figure(
                        go.Bar(
                            x=[f"#{label}" for label, _ in eot_sorted_votes],
                            y=[count for _, count in eot_sorted_votes],
                            marker_color=[
                                "#2ECC71" if label == eot_vote.winning_label else "#EF4444"
                                for label, _ in eot_sorted_votes
                            ],
                        )
                    )
                    eot_fig.update_layout(
                        title=f"Votos bajo EOT-PGD (de {eot_vote.num_samples} copias)",
                        xaxis_title="Identidad",
                        yaxis_title="Votos",
                        xaxis_type="category",
                        height=280,
                        margin=dict(t=40, b=40),
                    )
                    st.plotly_chart(eot_fig, width='stretch')

                if eot_vote.winning_label == picked_identity:
                    st.success(
                        "La defensa resiste incluso al ataque adaptativo: "
                        f"el voto mayoritario ({eot_vote.winning_votes}/"
                        f"{eot_vote.num_samples}) sigue siendo Identidad "
                        f"#{picked_identity}, a este sigma ({used_sigma:.3f}).",
                        icon=":material/shield:",
                    )
                elif eot_vote.winning_label == shown_target:
                    st.error(
                        "El ataque adaptativo rompe la defensa: el voto "
                        "mayoritario pasa a ser la identidad objetivo del "
                        f"atacante (#{shown_target}) — a diferencia del "
                        "ataque no adaptativo del paso 2. A este sigma "
                        f"({used_sigma:.3f}), la defensa no basta frente a "
                        "un adversario que la conoce y la tiene en cuenta "
                        "al optimizar.",
                        icon=":material/dangerous:",
                    )
                else:
                    st.warning(
                        "El ataque adaptativo rompe el voto correcto, pero "
                        f"sin llegar a la identidad objetivo (queda en "
                        f"#{eot_vote.winning_label}).",
                        icon=":material/gpp_maybe:",
                    )
                st.caption(
                    "Nota honesta: esto no es un fallo del proyecto, es el "
                    "resultado que predice la literatura (SmoothAdv, Salman "
                    "et al. 2019) — randomized smoothing certificado "
                    "necesita un sigma bien calibrado (o reentrenamiento "
                    "adversario) para resistir a un atacante que conoce la "
                    "defensa. El paso 2 muestra 'lo que ve un atacante que "
                    "no conoce la defensa'; este paso muestra 'lo que ve "
                    "uno que sí la conoce' — ambos son necesarios para "
                    "entender el alcance real de la protección."
                )

# =======================================================================
# BLOQUE 4 — Conclusión
# =======================================================================
with tab_conclusion:
    st.header("Bloque 4 — Conclusión", icon=":material/flag:")
    st.caption(
        "Cierre del pipeline: la propuesta de valor, cuánto rendimiento "
        "real da una sola ejecución del circuito (con su techo real, no "
        "uno de marketing), y la extensión natural que queda fuera de "
        "esta demo."
    )

    st.subheader("La propuesta de valor", icon=":material/verified:")
    st.markdown(
        "> Usamos un ordenador cuántico de IBM para generar ruido cuyo "
        "origen se puede auditar, y con él "
        "defendemos sistemas de reconocimiento facial de los mismos "
        "ataques adversarios que hoy dependen de confiar ciegamente en "
        "el generador."
    )
    st.markdown(
        "#### Cambiamos «confía en que el ruido es aleatorio» "
        "por «aquí está de dónde salió, y se puede auditar».",
        text_alignment="center",
    )

    st.subheader(
        "Cuánto ruido da una sola ejecución — y dónde está el techo real",
        icon=":material/bolt:",
    )

    _drbg_bench = _cached_drbg_throughput_benchmark()
    _REFERENCE_SAMPLES = 200  # el valor por defecto del Bloque 3
    _photos_per_sec = _drbg_bench["copies_per_sec"] / _REFERENCE_SAMPLES
    _bytes_per_photo = _drbg_bench["bytes_per_copy"] * _REFERENCE_SAMPLES

    col_stat1, col_stat2, col_stat3 = st.columns(3)
    with col_stat1:
        st.metric("Ejecuciones del circuito necesarias", "1")
        st.caption("una semilla validada por XEB — nunca se reutiliza")
    with col_stat2:
        st.metric("Ruido por foto defendida", f"{_bytes_per_photo / 1024 / 1024:.1f} MB")
        st.caption(f"{_REFERENCE_SAMPLES} copias ruidosas votadas (Bloque 3)")
    with col_stat3:
        st.metric(
            "Fotos/hora a este ritmo",
            f"{_photos_per_sec * 3600:,.0f}".replace(",", "."),
        )
        st.caption(f"medido en vivo aquí — {_drbg_bench['copies_per_sec']:.0f} copias/s de DRBG")

    with st.expander(
        "¿De verdad no tiene techo? — el techo real de un DRBG, y por qué "
        "igualmente conviene resembrar mucho antes de llegar a él",
        icon=":material/dns:",
    ):
        _reseed_interval = 2**48  # NIST SP 800-90A, Tabla 2, Sección 10.1
        _max_bits_per_request = 2**19  # ídem
        _max_total_bytes = _reseed_interval * (_max_bits_per_request // 8)
        _years_at_current_rate = (
            _reseed_interval / _drbg_bench["copies_per_sec"] / 60 / 60 / 24 / 365
        )

        st.markdown(
            "**Sí tiene techo — uno real, del propio estándar, no "
            "'infinito'.** NIST SP 800-90A (Tabla 2, Sección 10.1, la "
            "misma tabla que referencia `HMAC_DRBG` en la Sección "
            "10.1.2.5) fija dos límites concretos para cualquier DRBG "
            "basado en SHA-256:"
        )
        st.markdown(
            f"- **Por petición**: máximo 2¹⁹ bits (64 KB) en una sola "
            "llamada a `Generate`.\n"
            f"- **Antes de resembrar**: máximo **2⁴⁸ peticiones** "
            "(`reseed_interval`) con la misma semilla — a partir de ahí, "
            "el propio estándar exige mezclar entropía nueva antes de "
            "seguir generando."
        )
        st.markdown(
            f"Con el tamaño máximo de petición que permite el estándar, "
            f"2⁴⁸ peticiones son **{_max_total_bytes / 1e18:.1f} exabytes** "
            "— un techo real, solo que astronómico. A la velocidad "
            f"medida arriba en esta máquina ({_drbg_bench['copies_per_sec']:.0f} "
            f"peticiones/s sin parar nunca), alcanzarlo llevaría del "
            f"orden de **{_years_at_current_rate:,.0f}".replace(",", ".")
            + " años**. Por eso la validación de una sola semilla "
            "'alcanza de sobra' para cualquier demo — no porque no haya "
            "techo, sino porque el techo real está fuera de cualquier "
            "escala humana."
        )
        st.caption(
            "`seed_management/drbg.py` documenta explícitamente que no "
            "implementa este chequeo de `reseed_interval` — irrelevante "
            "al volumen de este hackathon. En un despliegue real sí "
            "habría que aplicarlo."
        )
        st.markdown(
            "**Pero el techo formal no es la razón real para resembrar "
            "a menudo — la seguridad sí lo es.** `HMAC_DRBG` tiene "
            "*resistencia a backtracking*: si alguien capturase el "
            "estado interno (`K`, `V`) en un momento dado, no podría "
            "reconstruir el ruido generado *antes* de ese momento. Pero "
            "no ofrece lo contrario (*forward secrecy*): todo lo que se "
            "genere *después* de una fuga de estado queda comprometido "
            "hasta la siguiente resiembra. Cuanto más tiempo pase una "
            "semilla sin resembrarse, más larga es esa ventana de "
            "exposición — con independencia de lo lejos que esté el "
            "techo formal de bits."
        )
        st.markdown(
            "Esto no es una limitación que haya que sortear — es la "
            "misma tesis de auditabilidad del proyecto aplicada a la "
            "política operativa: resembrar a menudo desde entropía "
            "cuántica validada por XEB *fresca* (un nuevo circuito, un nuevo "
            "bloque de Bitcoin, un nuevo XEB público) da una cadena "
            "continua de eventos verificables, en vez de estirar un "
            "único secreto validado para siempre y volver a depender "
            "de la confianza ciega a partir de ahí. Es exactamente por "
            "esto que la reserva del Bloque 2 ya trata cada semilla "
            "validada por XEB como de un solo uso, en vez de exprimir una "
            "sola indefinidamente."
        )

    st.subheader("La extensión natural: DP-SGD en entrenamiento", icon=":material/model_training:")
    st.write(
        "Randomized smoothing (este proyecto) y DP-SGD comparten la "
        "misma pregunta — ¿quién genera el ruido y cómo se comprueba? — "
        "aplicada a dos momentos distintos "
        "del ciclo de vida del modelo: inferencia aquí, entrenamiento "
        "en DP-SGD. La integración sería la misma idea de este proyecto, "
        "un nivel más abajo: sustituir el generador de ruido interno de "
        "una librería de DP-SGD (Opacus para PyTorch, TensorFlow "
        "Privacy) — hoy un CSPRNG normal — por este mismo `HmacDrbg`, "
        "sembrado igual con una semilla validada por XEB del Bloque 2. El "
        "ruido ya no protegería una predicción, sino cada paso de "
        "descenso de gradiente durante el entrenamiento."
    )
    st.caption(
        "Queda como diseño documentado, no como demo (ver D13 en "
        "docs/DECISIONS.md): la integración con las estructuras internas de "
        "Opacus/TF Privacy no estaba garantizada en el tiempo del "
        "hackathon, y mezclar entrenamiento e inferencia en la misma "
        "demo diluía el storytelling centrado en el ataque de las "
        "gafas. La tesis y el DRBG que lo alimentaría son exactamente "
        "los mismos que ya funcionan en el Bloque 3."
    )
