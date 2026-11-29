"""Presentación del pitch: diapositivas + demo, en una sola app.

    ./.venv/bin/streamlit run ui/pitch_app.py

Sigue el guion de `docs/PITCH.md`. El caso de identidades (ataque y defensa)
va precalculado en `pitch_demo/precomputed/` (`pitch_demo/precompute.py`):
es una decisión real registrada, reconstruida y verificada, así que no se pierde
tiempo calculando en directo. En directo solo se hace lo que tiene que
verse en directo: la auditoría de esa decisión y la simulación del insider.

Navegación: botones de abajo, flechas del teclado o un mando de
presentaciones (AvPág / RePág). En las diapositivas con revelación, el
primer "siguiente" revela y el segundo pasa de diapositiva.

No carga PyTorch ni Qiskit en este proceso: la auditoría corre en un
proceso aparte (`seed_pool/verify_inference.py --json`), como en la
pestaña Demo de `ui/app.py`.
"""

from __future__ import annotations

import base64
import copy
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ASSETS = ROOT / "ui" / "assets"
PRE = ROOT / "pitch_demo" / "precomputed"
SEED_POOL = ROOT / "seed_pool"

P = {
    "bg": "#070A12", "panel": "#121A2C", "panel2": "#0C1120", "line": "#2E3852",
    "text": "#F4F6FB", "sub": "#B9C0D0", "q": "#8B7CF6", "q2": "#22D3EE",
    "good": "#2ECC71", "bad": "#EF4444", "warn": "#F5B942",
}

# (id, título corto, número de pasos). Con 2 pasos, el primero pregunta y
# el segundo revela.
SLIDES = [
    ("title", "Portada", 1),
    ("panda", "El panda", 2),
    ("stop", "La señal", 2),
    ("glasses", "Las gafas", 2),
    ("adversarial", "Ejemplos adversarios", 1),
    ("defense", "La defensa", 1),
    ("hole", "El agujero: el ruido", 1),
    ("quantum", "Por qué cuántica", 1),
    ("done", "Ya se ha hecho", 1),
    ("built", "Lo que hemos construido", 1),
    ("act1", "Demo · Ataque", 2),
    ("act2", "Demo · Defensa", 2),
    ("act3", "Demo · Auditoría en directo", 1),
    ("where", "Dónde estamos", 1),
    ("close", "Cierre", 1),
]

PLAIN = {
    "registro íntegro": "El registro es coherente consigo mismo",
    "registro publicado en Rekor al decidir": "Se publicó en un registro público en el momento de decidir",
    "registro publicado en Rekor": "Se publicó en un registro público",
    "auditoría de la semilla": "El azar salió del ordenador cuántico de IBM y se selló antes de usarse",
    "semilla = la del registro": "Se usó la semilla declarada",
    "siguiente semilla en orden": "Nadie eligió qué semilla usar",
    "modelo = el registrado": "Mismo modelo de IA",
    "foto = la registrada": "Misma foto",
    "ruido = el derivado de la semilla": "El azar usado sale de esa semilla",
    "decisión recalculada = la publicada": "Recalculándolo desde fuera, sale la misma decisión",
}

# Lo mismo, dicho cuando falla: lo que delata al insider.
FAIL = {
    "registro íntegro": "el registro no es coherente consigo mismo",
    "registro publicado en Rekor al decidir": "no coincide con lo que se publicó en el registro público",
    "registro publicado en Rekor": "no coincide con lo que se publicó en el registro público",
    "auditoría de la semilla": "esa semilla no supera su auditoría",
    "semilla = la del registro": "la semilla no es la declarada",
    "siguiente semilla en orden": "se saltó el orden de las semillas",
    "modelo = el registrado": "el modelo no es el registrado",
    "foto = la registrada": "la foto no es la registrada",
    "ruido = el derivado de la semilla": "el azar usado no sale de la semilla",
    "decisión recalculada = la publicada": "recalculándolo desde fuera sale otra decisión",
}

INSIDER = {
    "Cambia el resultado (que gane Bob)": "result",
    "Usa otro azar": "noise",
    "Usa otra semilla que le conviene": "seed",
}

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;700&family=JetBrains+Mono:wght@400;700&display=swap');
:root {{ color-scheme: dark; }}
html, body, .stApp {{ background: {P['bg']} !important; color: {P['text']}; }}
.stApp {{ background: radial-gradient(1200px 600px at 80% -10%, #1a1440 0%, {P['bg']} 60%) !important; }}
header[data-testid="stHeader"], footer, #MainMenu, div[data-testid="stToolbar"],
div[data-testid="stDecoration"], div[data-testid="stStatusWidget"] {{ display: none !important; }}
.block-container {{ padding: 1.4rem 3rem 1rem !important; max-width: 1400px; }}
.stApp, .stApp p, .stApp label, .stMarkdown div {{ font-family: 'Space Grotesk', sans-serif; }}
.mono {{ font-family: 'JetBrains Mono', monospace !important; }}
.kicker {{ color: {P['q2']}; font: 700 14px 'JetBrains Mono', monospace; letter-spacing: .18em; text-transform: uppercase; }}
.h1 {{ color: {P['text']}; font-size: 54px; font-weight: 700; line-height: 1.05; margin: 6px 0 10px; }}
.h2 {{ color: {P['text']}; font-size: 40px; font-weight: 700; line-height: 1.1; margin: 6px 0 8px; }}
.lead {{ color: {P['sub']}; font-size: 22px; line-height: 1.4; }}
.panel {{ background: {P['panel']}; border: 1px solid {P['line']}; border-radius: 16px; padding: 18px 20px; }}
.cite {{ color: {P['sub']}; font: 400 14px 'JetBrains Mono', monospace; margin-top: 10px; }}
.big {{ font-size: 30px; font-weight: 700; color: {P['text']}; line-height: 1.25; }}
.pill {{ display:inline-block; padding: 4px 12px; border-radius: 999px; font: 700 13px 'JetBrains Mono', monospace; }}
.live {{ background: {P['bad']}22; color: {P['bad']}; border: 1px solid {P['bad']}; animation: pulse 1.4s infinite; }}
.pre {{ background: {P['q']}22; color: {P['q']}; border: 1px solid {P['q']}; }}
@keyframes pulse {{ 0%,100% {{ opacity: 1 }} 50% {{ opacity: .45 }} }}
@keyframes fadeup {{ from {{ opacity: 0; transform: translateY(14px) }} to {{ opacity: 1; transform: none }} }}
@keyframes scan {{ 0% {{ top: -4% }} 100% {{ top: 102% }} }}
@keyframes glitch {{
  0% {{ clip-path: inset(0 0 0 0); transform: none; filter: none; }}
  15% {{ clip-path: inset(12% 0 58% 0); transform: translate(-14px, 0); filter: hue-rotate(90deg) saturate(3); }}
  30% {{ clip-path: inset(62% 0 8% 0); transform: translate(12px, 0); filter: hue-rotate(-60deg); }}
  45% {{ clip-path: inset(30% 0 40% 0); transform: translate(-6px, 0); filter: invert(.2); }}
  60% {{ clip-path: inset(0 0 0 0); transform: translate(4px, 0); filter: contrast(2); }}
  100% {{ clip-path: inset(0 0 0 0); transform: none; filter: none; }}
}}
@keyframes vanish {{ 0% {{ opacity: 1 }} 70% {{ opacity: 1 }} 100% {{ opacity: 0 }} }}
@keyframes appear {{ 0% {{ opacity: 0 }} 100% {{ opacity: 1 }} }}
@keyframes grow {{ from {{ width: 0 }} }}
.fade {{ animation: fadeup .6s ease both; }}
.screen {{ position: relative; height: 430px; border-radius: 16px; overflow: hidden; background: #000;
  border: 1px solid {P['line']}; }}
.screen.sm {{ height: 300px; }}
.screen.sm .tag .who {{ font-size: 24px; }}
.screen img {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }}
.screen .before {{ animation: glitch 1.1s steps(1) .2s both, vanish 1.5s ease .2s forwards; }}
.screen .after {{ opacity: 0; animation: appear .01s 1.5s forwards, glitch .9s steps(1) 1.5s both; }}
.screen .grid {{ position: absolute; inset: 0; pointer-events: none;
  background-image: linear-gradient({P['q2']}22 1px, transparent 1px), linear-gradient(90deg, {P['q2']}22 1px, transparent 1px);
  background-size: 28px 28px; animation: vanish 2.4s ease forwards; }}
.screen .scan {{ position: absolute; left: 0; right: 0; height: 4px; background: {P['q2']};
  box-shadow: 0 0 24px 6px {P['q2']}; animation: scan 1.2s linear 0s 2 both; }}
.screen .tag {{ position: absolute; left: 16px; right: 16px; bottom: 16px; padding: 12px 16px; border-radius: 12px;
  background: rgba(7,10,18,.86); border: 2px solid {P['bad']}; opacity: 0; animation: fadeup .5s ease 2.2s forwards; }}
.screen .tag .who {{ color: {P['bad']}; font: 700 30px 'JetBrains Mono', monospace; }}
.screen .tag .conf {{ color: {P['text']}; font: 400 16px 'JetBrains Mono', monospace; }}
.label {{ color: {P['sub']}; font: 700 13px 'JetBrains Mono', monospace; letter-spacing: .14em;
  text-transform: uppercase; margin: 0 0 8px; }}
.chk {{ display:flex; gap:12px; padding:8px 4px; border-bottom:1px solid {P['line']}; animation: fadeup .35s ease both; }}
.stButton button {{ border-radius: 12px; font-weight: 700; }}
.st-key-navbar {{ position: fixed; bottom: 0; left: 0; right: 0; z-index: 999; padding: 10px 3rem 12px;
  background: linear-gradient(transparent, {P['bg']} 35%); }}
</style>
"""


# ------------------------------------------------------------------ util

def html(s: str) -> None:
    st.markdown(s, unsafe_allow_html=True)


@lru_cache(maxsize=None)
def b64(path: str) -> str:
    p = Path(path)
    mime = "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"


@lru_cache(maxsize=None)
def case() -> dict:
    return json.loads((PRE / "case.json").read_text())


def load_entry() -> dict:
    """La decisión que se audita: la misma que está precalculada."""
    log = json.loads((SEED_POOL / "inference_log.json").read_text())
    seq = case()["decision"]["sequence"]
    return next(e for e in log if e["record"]["sequence"] == seq)


def seed_audit(seed_id: str) -> dict:
    return json.loads((SEED_POOL / "auditorias" / f"{seed_id}.json").read_text())


def name(label: int) -> str:
    """Nombre ficticio de cada identidad: Alice (#34) y Bob (#7)."""
    return case()["names"].get(str(label), f"persona #{label}")


def who(label: int) -> str:
    return f"{name(label)} (#{label})"


def pct(x: float, decimals: int = 1) -> str:
    return f"{x * 100:.{decimals}f}".replace(".", ",") + " %"


def audit_excerpt(seed_id: str) -> str:
    """Extracto legible del JSON de auditoría publicado (sin los tokens en
    base64 ni las 256 entradas de counts)."""
    full = seed_audit(seed_id)
    a = full["audit_record"]
    counts = list(a["counts"].items())
    excerpt = {
        "seed_id": full["seed_id"],
        "circuito": {"tipo": "RCS", "qubits": a["num_qubits"], "profundidad": a["depth"],
                     "elegido_por_bloque_bitcoin": a["block_height"]},
        "ibm": {"backend": a["backend_name"], "job_id": a["job_id"], "enviado": a["submitted_at"],
                "shots": a["shots"], "xeb": round(a["xeb_score"], 3)},
        "counts": {**dict(counts[:3]), "…": f"{len(counts) - 3} resultados más"},
        "commitment_sha256": a["commitment_sha256"],
        "sellos_tsa": [{"tsa": t["tsa_name"], "hora": t["gen_time"]} for t in a["tsa_tokens"]],
        "rekor": {"log_index": a["rekor_entry"]["log_index"], "hora": a["rekor_entry"]["integrated_time"]},
        "drand": {"ronda": a["drand_round"], "regla": a["drand_round_rule"]},
        "semilla_revelada": full["seed_bits_hex"][:32] + "…",
    }
    return json.dumps(excerpt, indent=2, ensure_ascii=False)


def hhmmss(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%H:%M:%S UTC")


def header(kicker: str, title: str, lead: str = "", badge: str = "") -> None:
    pill = {"live": '<span class="pill live">● EN DIRECTO</span>',
            "pre": f'<span class="pill pre">PRECALCULADO · decisión real #{case()["decision"]["sequence"]}</span>'}.get(badge, "")
    html(f'<div class="fade" style="margin-bottom:30px"><div class="kicker">{kicker} {pill}</div>'
         f'<div class="h2">{title}</div>' + (f'<div class="lead">{lead}</div>' if lead else "") + "</div>")


def screen_reveal(before: str, after: str, who: str, conf: str, cls: str = "") -> str:
    return (f'<div class="screen {cls}"><img class="before" src="{before}"><img class="after" src="{after}">'
            f'<div class="grid"></div><div class="scan"></div>'
            f'<div class="tag"><div class="conf">LA IA VE</div><div class="who">{who}</div>'
            f'<div class="conf">{conf}</div></div></div>')


def caption(label: int) -> str:
    """Nombre e identidad debajo de cada foto."""
    return (f'<div style="text-align:center;margin-top:8px"><span style="color:{P["text"]};font-size:22px;'
            f'font-weight:700">{name(label)}</span> <span class="mono" style="color:{P["sub"]};font-size:16px">'
            f'· identidad #{label}</span></div>')


def screen_static(src: str, cls: str = "") -> str:
    return f'<div class="screen {cls}"><img src="{src}"></div>'


def card(title: str, lines: list[str], color: str, delay: float = 0, size: int = 19) -> str:
    body = "".join(f'<div style="color:{P["text"]};font-size:{size}px;line-height:1.4">{ln}</div>' for ln in lines)
    return (f'<div class="fade" style="flex:1;min-width:150px;padding:14px 16px;border-radius:14px;'
            f'background:{P["panel"]};border-top:4px solid {color};animation-delay:{delay}s">'
            f'<div style="color:{color};font-weight:700;font-size:{size + 1}px;margin-bottom:6px">{title}</div>{body}</div>')


def row(cards: list[str], arrows: bool = True) -> None:
    sep = f'<div style="align-self:center;color:{P["sub"]};font-size:24px">→</div>' if arrows else ""
    html(f'<div style="display:flex;gap:10px;flex-wrap:wrap;margin:14px 0">{sep.join(cards)}</div>')


def verdict(ok: bool, title: str, detail: str = "") -> None:
    c = P["good"] if ok else P["bad"]
    html(f'<div class="fade" style="padding:16px 20px;border-radius:14px;border:2px solid {c};background:{c}1f;'
         f'margin:12px 0"><div style="color:{c};font-size:28px;font-weight:700">{"✓" if ok else "✗"} {title}</div>'
         + (f'<div style="color:{P["text"]};font-size:17px;margin-top:4px">{detail}</div>' if detail else "")
         + "</div>")


# -------------------------------------------------------- auditoría viva

def run_audit(entry: dict, *, online: bool) -> dict:
    """Auditoría en un proceso aparte (Qiskit y PyTorch no conviven con
    Streamlit en el mismo proceso)."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(entry, f)
    cmd = [sys.executable, str(SEED_POOL / "verify_inference.py"), "--json", "--entry-file", f.name]
    if not online:
        cmd.append("--offline")
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=str(ROOT))
    finally:
        Path(f.name).unlink(missing_ok=True)
    lines = proc.stdout.strip().splitlines()
    if not lines or not lines[-1].startswith("{"):
        return {"passed": False, "seconds": time.time() - t0,
                "checks": [{"name": "auditoría", "ok": False,
                            "detail": f"no se pudo ejecutar: {proc.stderr.strip()[-300:]}"}]}
    out = json.loads(lines[-1])
    out["seconds"] = time.time() - t0
    return out


def forge(entry: dict, kind: str) -> dict:
    """Lo que haría un insider: cambiar algo y recalcular el hash del
    registro para que parezca coherente."""
    from seed_management.inference_log import record_digest

    forged = copy.deepcopy(entry)
    rec = forged["record"]
    if kind == "result":
        rec["winning_label"] = case()["target"]  # que gane Bob
        rec["votes_per_label"] = {str(case()["target"]): rec["num_samples"]}
    elif kind == "noise":
        rec["noise_sha256"] = "ab" * 32
    else:
        others = sorted(p.stem for p in (SEED_POOL / "auditorias").glob("*.json") if p.stem != rec["seed_id"])
        rec["seed_id"] = others[0]
    forged["record_sha256"] = record_digest(rec)
    return forged


def show_checks(checks: list[dict], animate: bool) -> None:
    box = st.empty()
    rows = []
    for i, c in enumerate(checks):
        icon, color = {True: ("✓", P["good"]), False: ("✗", P["bad"]), None: ("–", P["sub"])}[c["ok"]]
        rows.append(
            f'<div class="chk" style="animation-delay:{i * 0.08 if animate else 0}s">'
            f'<div style="color:{color};font-weight:800;font-size:22px;width:22px">{icon}</div>'
            f'<div><div style="color:{P["text"]};font-weight:600;font-size:18px">{PLAIN.get(c["name"], c["name"])}</div>'
            f'<div class="mono" style="color:{P["sub"]};font-size:12px">{c["name"]} · {c["detail"][:140]}</div>'
            f'</div></div>')
    box.markdown(f'<div class="panel" style="padding:6px 14px">{"".join(rows)}</div>', unsafe_allow_html=True)


# --------------------------------------------------------------- slides

def s_title(step: int) -> None:
    html(f'<div class="fade" style="margin-top:9vh">'
         f'<div class="kicker">Qiskit Fall Fest 2026 · 42 Madrid</div>'
         f'<div class="h1" style="font-size:72px">¿De quién te fías?</div>'
         f'<div class="lead" style="font-size:26px;max-width:900px">Azar cuántico auditable para defender '
         f'a la inteligencia artificial.</div>'
         f'<div style="margin-top:9vh" class="big">Vamos a jugar a un juego.</div>'
         f'<div class="lead">Os enseñamos una foto y nos decís qué veis.</div></div>')


def _reveal_slide(step: int, n: int, question: str, before: str, after: str, who: str, conf: str,
                  human: str, cite: str, extra: str = "") -> None:
    header(f"Foto {n} de 3", question)
    left, right = st.columns(2, gap="large")
    with left:
        html(f'<div class="label">Lo que veis</div>{screen_static(before)}')
        if step:
            html(f'<div class="fade" style="color:{P["text"]};font-size:20px;margin-top:10px">{human}</div>')
    with right:
        if step:
            html(f'<div class="label" style="color:{P["bad"]}">Lo que ve la IA</div>'
                 + screen_reveal(before, after, who, conf))
            html(f'<div class="cite fade" style="animation-delay:2.4s">{cite}</div>' + extra)
        else:
            html(f'<div class="label">Lo que ve la IA</div>'
                 f'<div class="screen" style="display:flex;align-items:center;justify-content:center">'
                 f'<div class="mono" style="color:{P["sub"]};font-size:64px;position:static">?</div></div>')
            if st.button("Revelar", icon=":material/visibility:", type="primary", key=f"reveal_{n}"):
                st.session_state.step = 1
                st.rerun()


def s_panda(step: int) -> None:
    _reveal_slide(step, 1, "¿Qué veis aquí?", b64(str(ASSETS / "panda_adversarial.png")),
                  b64(str(ASSETS / "gibbon_target.jpg")), "GIBÓN", "99,3 % de confianza",
                  "Un panda, con un ruido invisible al ojo añadido encima.",
                  "Goodfellow et al. · Explaining and Harnessing Adversarial Examples · 2014",
                  f'<div class="cite">Ilustración: foto de un gibón (CC0), no la del paper.</div>')


def s_stop(step: int) -> None:
    _reveal_slide(step, 2, "¿Y esta señal?", b64(str(ASSETS / "stop_sign_perturbed.png")),
                  b64(str(ASSETS / "speed_limit_45_target.png")), "LÍMITE 45",
                  "en el 84,8 % de los fotogramas, desde un coche en marcha",
                  "Un stop con unas pegatinas.",
                  "Eykholt et al. · Robust Physical-World Attacks on Deep Learning Models · CVPR 2018")


def s_glasses(step: int) -> None:
    _reveal_slide(step, 3, "¿Quién es esta persona?", b64(str(ASSETS / "glasses_attacker.png")),
                  b64(str(ASSETS / "glasses_target_milla_jovovich.png")), "MILLA JOVOVICH",
                  "con unas gafas impresas en una impresora doméstica",
                  "Un investigador del propio estudio, con unas gafas impresas.",
                  "Sharif et al. · Accessorize to a Crime · ACM CCS 2016")


def _numgrid(vals, other=None, color=None) -> str:
    cells = []
    for i, r in enumerate(vals):
        for j, v in enumerate(r):
            changed = other is not None and abs(other[i][j] - v) > 1e-9
            bg = f"{color}33" if changed else P["panel2"]
            fg = color if changed else P["text"]
            cells.append(f'<div class="mono" style="background:{bg};color:{fg};padding:6px 0;'
                         f'text-align:center;font-size:15px;border-radius:4px">{v:.2f}</div>')
    return (f'<div style="display:grid;grid-template-columns:repeat(6,1fr);gap:4px;'
            f'padding:10px;background:{P["panel"]};border-radius:12px">{"".join(cells)}</div>')


def s_adversarial(step: int) -> None:
    c = case()
    header("El ataque", "Se llama <i>adversarial examples</i>",
           "Las IA no ven caras ni señales: ven números, píxel a píxel, y deciden con una red neuronal.")
    a, b, d = st.columns([1.1, 1.3, 1.1], gap="large")
    with a:
        html(f'<div class="label">Una foto</div>{screen_static(b64(str(PRE / "original.png")))}{caption(c["source"])}')
    with b:
        html(f'<div class="label">Lo que ve la IA (un trozo de 6×6)</div>'
             + _numgrid(c["patch_original"])
             + f'<div class="lead" style="margin-top:14px;font-size:19px">Un atacante cambia esos números lo justo '
               f'para engañar a la red, sin que una persona note nada.</div>')
    with d:
        html(f'<div class="label">Imaginad</div>'
             + card("Control de acceso", ["aeropuerto", "verificación bancaria", "entrada a un edificio"], P["bad"])
             + f'<div class="lead" style="margin-top:14px;font-size:19px">Alguien entra como si fuera otra persona.</div>')


def s_defense(step: int) -> None:
    c = case()
    header("La defensa", "<i>Randomized smoothing</i>",
           "Una de las defensas más sólidas, con garantía matemática: en vez de mirar la foto una vez, "
           "la mira cientos de veces con ruido aleatorio y vota. El cambio del atacante se ahoga en el ruido.")
    thumbs = "".join(
        f'<img class="fade" src="{b64(str(PRE / f"noisy_{i:02d}.png"))}" '
        f'style="width:100%;border-radius:8px;animation-delay:{0.12 * i}s">' for i in range(c["num_thumbs"]))
    a, b = st.columns([1, 2], gap="large")
    with a:
        html(f'<div class="label">Foto</div>{screen_static(b64(str(PRE / "original.png")))}{caption(c["source"])}')
    with b:
        html(f'<div class="label">Cientos de copias de {name(c["source"])}, cada una con ruido distinto</div>'
             f'<div style="display:grid;grid-template-columns:repeat(6,1fr);gap:8px">{thumbs}</div>'
             f'<div class="fade big" style="margin-top:18px;animation-delay:1.6s">→ cada copia vota, gana la mayoría</div>')


def s_hole(step: int) -> None:
    header("El agujero", "Todo depende de ese ruido. Y alguien lo genera.",
           "Si quien controla el generador lo hace predecible, puede preparar un ataque a medida y nadie lo nota.")
    a, b = st.columns([1.25, 1], gap="large")
    with a:
        html(f'<div class="panel fade" style="border-left:6px solid {P["warn"]};animation-delay:.3s">'
             f'<div class="kicker" style="color:{P["warn"]}">Ya ha pasado · EE. UU. · 2005–2011</div>'
             f'<div class="big" style="margin:8px 0">Eddie Tipton</div>'
             f'<div style="color:{P["text"]};font-size:19px;line-height:1.5">Director de seguridad informática de '
             f'la Multi-State Lottery Association. Programó el generador de números aleatorios para que ciertos '
             f'días los resultados fueran predecibles. Amañó premios en <b>5 estados</b> durante <b>6 años</b>.</div>'
             f'<div style="color:{P["bad"]};font-size:22px;font-weight:700;margin-top:12px">2017: condenado a '
             f'hasta 25 años de prisión.</div>'
             f'<div class="cite">Caso Hot Lotto (Iowa)</div></div>')
    with b:
        html(f'<div class="fade" style="margin-top:30px;animation-delay:1s">'
             f'<div class="big" style="font-size:34px">Un ordenador clásico no puede demostrar que su azar no '
             f'estaba decidido de antemano.</div>'
             f'<div class="big" style="font-size:34px;color:{P["warn"]};margin-top:16px">Solo puede prometerlo.</div>'
             f'</div>')


def s_quantum(step: int) -> None:
    header("La salida", "La cuántica es la única tecnología que puede llegar a demostrarlo")
    a, b = st.columns(2, gap="large")
    with a:
        html(card("Ordenador clásico", [
            "La salida depende de un estado interno.",
            "Si conoces el estado, predices la salida.",
            "Desde fuera no se distingue de un buen azar.",
            f'<b style="color:{P["warn"]}">→ hay que fiarse de quien lo opera</b>',
        ], P["sub"], .2))
    with b:
        html(card("Ordenador cuántico", [
            "El resultado no existe antes de medirlo.",
            "Eso se puede comprobar desde fuera.",
            "Sin mirar dentro del aparato.",
            f'<b style="color:{P["q2"]}">→ sin fiarse del aparato ni de quien lo opera</b>',
        ], P["q2"], .6))
    html(f'<div class="lead fade" style="margin-top:22px;animation-delay:1.2s">La garantía es física o '
         f'computacional, según el método. Nunca "confía en mí".</div>')


def s_done(step: int) -> None:
    header("No es teoría", "En 2025 ya se demostró, de dos formas")
    a, b = st.columns(2, gap="large")
    with a:
        html(card("NIST · CURBy", [
            "Números aleatorios certificados con fotones entrelazados (test de Bell).",
            f'<b style="color:{P["warn"]}">Públicos: todo el mundo ve los números.</b>',
            "Sirve para sorteos. Una defensa necesita que su ruido sea secreto mientras lo usa.",
        ], P["sub"], .2))
    with b:
        html(card("JPMorganChase + Quantinuum · Nature 2025", [
            "<b>71.313 bits</b> aleatorios certificados.",
            "Ordenador cuántico de <b>56 qubits</b>, accedido por internet.",
            f'<b style="color:{P["q2"]}">Privados: solo los conoce quien los pide.</b>',
            "Es el tipo que necesita una IA.",
        ], P["q2"], .6))
    html(f'<div class="panel fade" style="margin-top:20px;border:2px solid {P["q"]};animation-delay:1.2s">'
         f'<div class="big">Nuestra pregunta: ¿cómo llevamos eso a una IA real, en la nube de IBM, '
         f'y hacemos que cada decisión se pueda auditar?</div></div>')


def _chain(entry: dict, size: int = 19) -> None:
    from seed_management.drand_beacon import round_time

    a = seed_audit(entry["record"]["seed_id"])["audit_record"]
    tsa = sorted(t["gen_time"] for t in a["tsa_tokens"])
    r = entry["record"]
    row([
        card("1 · Bitcoin → circuito RCS", [f"bloque #{a['block_height']}",
                                            f"elige un circuito aleatorio (RCS) de {a['num_qubits']} qubits",
                                            f"profundidad {a['depth']}"], P["sub"], .1, size),
        card("2 · IBM cuántico", [a["backend_name"], f"XEB {a['xeb_score']:.2f}".replace('.', ','),
                                  f"enviado {hhmmss(a['submitted_at'])}"], P["q"], .3, size),
        card("3 · Sellado en público", ["2 autoridades de sellado", f"Rekor #{a['rekor_entry']['log_index']}",
                                        hhmmss(tsa[-1])], P["q2"], .5, size),
        card("4 · drand", [f"ronda #{a['drand_round']}", "aún no existía al sellar",
                           f"salió {round_time(a['drand_round']).strftime('%H:%M:%S UTC')}"], P["q2"], .7, size),
        card("5 · Semilla", ["mezcla de las tres", "secreta hasta usarse"], P["good"], .9, size),
        card("6 · Decisión", [f"#{r['sequence']} · gana {who(r['winning_label'])}",
                              f"Rekor #{entry['rekor_entry']['log_index']}", hhmmss(r["decided_at"])], P["good"], 1.1, size),
    ])


def s_built(step: int) -> None:
    header("Lo que hemos construido", "La cadena, sobre hardware real de IBM",
           "El azar sale de un circuito cuántico, se sella en público antes de usarse, y cada decisión "
           "queda registrada para que cualquiera pueda recalcularla.")
    entry = load_entry()
    _chain(entry, size=16)
    a, b = st.columns([1.6, 1], gap="large")
    with a:
        html('<div class="label">El registro de auditoría de esa semilla (extracto)</div>')
        st.code(audit_excerpt(entry["record"]["seed_id"]), language="json", height=330)
    with b:
        html(card("Público y verificable", [
            f"Decisión #{entry['record']['sequence']} · {entry['record']['decided_at'][:10]}.",
            "Publicada en el Rekor de producción de Sigstore.",
            f"Fichero completo: <span class='mono' style='font-size:14px'>seed_pool/auditorias/"
            f"{entry['record']['seed_id'][:8]}….json</span>",
            "Cualquiera puede descargarlo y repetir la auditoría.",
        ], P["q2"], .6, 17))


def s_act1(step: int) -> None:
    c = case()
    src, tgt = c["source"], c["target"]
    header("Demo · Acto 1", f"Atacamos un control de acceso facial: {name(src)} quiere entrar como {name(tgt)}",
           "Mismo ataque que el del panda, sobre nuestro modelo de reconocimiento facial.", badge="pre")
    if not step:
        a, b, d = st.columns(3, gap="medium")
        with a:
            html(f'<div class="label">Foto de {name(src)}</div>{screen_static(b64(str(PRE / "original.png")))}')
        with b:
            st.write("")
            if st.button("Atacar la foto", icon=":material/bug_report:", type="primary", key="attack"):
                st.session_state.step = 1
                st.rerun()
        verdict(True, f"Acceso concedido: {who(c['clean_pred'])}",
                f"{pct(c['clean_conf'])} de confianza. La foto es auténtica.")
        return
    cols = st.columns([1, 0.18, 1, 0.18, 1, 0.18, 1], gap="small")
    sign = lambda col, t: col.markdown(  # noqa: E731
        f'<div style="text-align:center;color:{P["sub"]};font-size:40px;margin-top:150px">{t}</div>',
        unsafe_allow_html=True)
    with cols[0]:
        html(f'<div class="label">Foto de {name(src)}</div>{screen_static(b64(str(PRE / "original.png")), "sm")}')
    sign(cols[1], "+")
    with cols[2]:
        html(f'<div class="label">Patrón de ruido (amplificado)</div>'
             f'<div class="fade">{screen_static(b64(str(PRE / "diff.png")), "sm")}</div>')
    sign(cols[3], "=")
    with cols[4]:
        html(f'<div class="label" style="color:{P["bad"]}">Foto infectada de {name(src)}</div>'
             f'<div class="fade" style="animation-delay:.6s;border:3px solid {P["bad"]};border-radius:18px">'
             f'{screen_static(b64(str(PRE / "attacked.png")), "sm")}</div>')
    sign(cols[5], "→")
    with cols[6]:
        html(f'<div class="label" style="color:{P["bad"]}">La IA identifica a {name(tgt)}</div>'
             + screen_reveal(b64(str(PRE / "attacked.png")), b64(str(PRE / "target.png")),
                             name(tgt).upper(), f"{pct(c['attacked_conf'])} de confianza", "sm"))
    verdict(False, f"El sistema cree que {name(src)} es {name(tgt)}",
            f"Ningún píxel cambia más de un {pct(c['max_pixel_change'], 0)}. Para un humano sigue siendo "
            f"{name(src)}; para la IA es {name(tgt)}, y le abre la puerta.")


def s_act2(step: int) -> None:
    c = case()
    header("Demo · Acto 2", "La defensa, con azar cuántico",
           f"{c['num_samples']} copias de la foto infectada de {name(c['source'])}, cada una con ruido derivado de una semilla "
           f"generada en un ordenador cuántico de IBM. Votan.", badge="pre")
    if not step:
        a, b = st.columns([1, 2], gap="large")
        with a:
            html(f'<div class="label" style="color:{P["bad"]}">Foto infectada de {name(c["source"])}</div>'
                 f'<div style="border:3px solid {P["bad"]};border-radius:18px">'
                 f'{screen_static(b64(str(PRE / "attacked.png")))}</div>')
        with b:
            s = c["seed"]
            html(card("Semilla cuántica", [f"<span class='mono'>{s['id'][:8]}…</span>",
                                           f"{s['backend']} · XEB {str(round(s['xeb'], 2)).replace('.', ',')}",
                                           f"job IBM <span class='mono'>{s['job_id'][:12]}…</span>",
                                           f"sellada y en Rekor #{s['rekor_log_index']}"], P["q"]))
            if st.button("Activar la defensa", icon=":material/shield:", type="primary", key="defend"):
                st.session_state.step = 1
                st.rerun()
        return
    a, b = st.columns([3, 2], gap="large")
    with a:
        thumbs = "".join(
            f'<img class="fade" src="{b64(str(PRE / f"noisy_{i:02d}.png"))}" '
            f'style="width:100%;border-radius:8px;animation-delay:{0.08 * i}s">' for i in range(c["num_thumbs"]))
        html(f'<div class="label" style="color:{P["bad"]}">{c["num_thumbs"]} de las {c["num_samples"]} copias '
             f'con ruido de la foto infectada de {name(c["source"])}</div>'
             f'<div style="display:grid;grid-template-columns:repeat(6,1fr);gap:8px">{thumbs}</div>')
    with b:
        votes = {int(k): v for k, v in c["votes"].items()}
        bars = []
        for label in [c["source"], c["target"]]:
            v = votes.get(label, 0)
            col = P["good"] if label == c["source"] else P["bad"]
            bars.append(
                f'<div style="margin:12px 0"><div style="display:flex;justify-content:space-between;color:{P["text"]};'
                f'font-size:20px"><span><b>{name(label)}</b> (#{label}){" · la real" if label == c["source"] else " · la que busca el atacante"}'
                f'</span><b class="mono">{v}</b></div><div style="background:{P["panel2"]};border-radius:8px;height:26px">'
                f'<div style="width:{max(v / c["num_samples"] * 100, 0.8):.1f}%;height:26px;border-radius:8px;'
                f'background:{col};animation:grow 1.4s ease 1s both"></div></div></div>')
        html(f'<div class="label">Votos</div><div class="panel">{"".join(bars)}</div>')
        sd = c["seed"]
        html('<div style="height:10px"></div>' + card("Azar de origen cuántico", [
            f"semilla <span class='mono'>{sd['id'][:8]}…</span> · {sd['backend']} · XEB {str(round(sd['xeb'], 2)).replace('.', ',')}",
            f"sellada y en Rekor #{sd['rekor_log_index']}"], P["q"], .4))
    verdict(True, f"La defensa recupera a {who(c['winning_label'])}",
            f"{votes.get(c['winning_label'], 0)} de {c['num_samples']} copias votan por ella.")
    html(f'<div class="fade" style="padding:14px 18px;border-radius:14px;border:2px dashed {P["bad"]};'
         f'animation-delay:1.6s"><div style="color:{P["bad"]};font-size:24px;font-weight:700">'
         f'¿Y si alguien hubiera trucado ese azar, como Tipton?</div></div>')


def s_act3(step: int) -> None:
    s = st.session_state
    entry = load_entry()
    header("Demo · Acto 3", "Auditamos esa decisión, desde fuera",
           "Cualquiera puede comprobar de dónde salió el azar y recalcular la decisión.", badge="live")
    _chain(entry, size=15)
    online = not s.get("offline_audit", False)
    left, right = st.columns(2, gap="large")
    with left:
        if st.button("Auditar esta decisión", icon=":material/verified:", type="primary", key="btn_audit"):
            with st.spinner("Auditando en directo: sellos, Rekor, drand, Bitcoin, IBM y recálculo del voto…"):
                s.audit = run_audit(entry, online=online)
            s.audit_anim = True
            s.pop("tamper", None)
            st.rerun()
        if s.get("audit"):
            res = s.audit
            verdict(res["passed"], "Auditoría superada" if res["passed"] else "La auditoría falla",
                    f"Regenerando el azar desde la semilla sale la misma decisión. "
                    f"({res['seconds']:.0f} s{'' if online else ', sin red'})" if res["passed"] else "")
            show_checks(res["checks"], s.pop("audit_anim", False))
    with right:
        html(f'<div class="label" style="color:{P["bad"]}">Simular un insider malicioso</div>')
        kind = st.radio("Qué manipula", list(INSIDER), horizontal=True, key="insider_kind",
                        label_visibility="collapsed")
        if st.button("Simular insider malicioso", icon=":material/gpp_bad:", key="btn_tamper"):
            with st.spinner("El insider altera el registro y recalcula su hash. Auditando…"):
                s.tamper = run_audit(forge(entry, INSIDER[kind]), online=False)
                s.tamper_kind = kind
            s.tamper_anim = True
            st.rerun()
        if s.get("tamper"):
            res = s.tamper
            failed = [FAIL.get(c["name"], c["name"]) for c in res["checks"] if c["ok"] is False]
            verdict(False, "Manipulación detectada", f"{s.tamper_kind}. Lo delata: " + "; ".join(failed)
                    if failed else s.tamper_kind)
            show_checks([c for c in res["checks"] if c["ok"] is not None], s.pop("tamper_anim", False))


def s_where(step: int) -> None:
    header("Dónde estamos", "Hoy, auditable. Mañana, certificable.")
    a, b = st.columns([2.1, 1], gap="large")
    with a:
        html(f'<img src="{b64(str(ROOT / "spoofing_cost" / "spoofing_cost_curve.png"))}" '
             f'style="width:100%;height:600px;object-fit:fill;border-radius:12px">')
    with b:
        html(card("Hoy · 8 qubits", ["Nuestra parte cuántica aún se puede imitar con un portátil.",
                                     "Por eso: sellado previo, mezcla con drand y Bitcoin, y auditoría."],
                  P["warn"], .2))
        html('<div style="height:10px"></div>' + card("El umbral medido", [
            "~50–60 qubits con conectividad en rejilla.",
            "El régimen en el que Quantinuum ya lo hizo."], P["q"], .5))
        html('<div style="height:10px"></div>' + card("El hardware", [
            "IBM acaba de sacar Nighthawk (rejilla, 120 qubits).",
            "Cuando llegue a la nube abierta, cambia un parámetro."], P["q2"], .8))


def s_close(step: int) -> None:
    html(f'<div class="fade" style="margin-top:10vh;max-width:1100px">'
         f'<div class="h1" style="font-size:46px">Un ordenador clásico solo puede prometer que su azar es justo.</div>'
         f'<div class="h1" style="font-size:46px;color:{P["q2"]}">Uno cuántico es la única tecnología que '
         f'puede llegar a demostrarlo.</div>'
         f'<div class="lead" style="font-size:26px;margin-top:22px">Hoy lo hacemos auditable: cualquier trampa se '
         f'detecta. Mañana, certificable.</div>'
         f'<div class="big" style="margin-top:6vh;font-size:40px">¿De quién te fías?</div></div>')
    refs = [
        "Goodfellow, Shlens y Szegedy · Explaining and Harnessing Adversarial Examples · ICLR 2015 (arXiv 2014)",
        "Eykholt et al. · Robust Physical-World Attacks on Deep Learning Visual Classification · CVPR 2018",
        "Sharif et al. · Accessorize to a Crime · ACM CCS 2016",
        "Cohen, Rosenfeld y Kolter · Certified Adversarial Robustness via Randomized Smoothing · ICML 2019",
        "Caso Hot Lotto (Eddie Tipton) · condena de 2017 · NBC News, CNN",
        "NIST y CU Boulder · CURBy, aleatoriedad certificada por test de Bell · Nature 2025",
        "Liu et al. (JPMorganChase, Quantinuum) · Certified randomness using a trapped-ion quantum processor · Nature 640 (2025)",
        "IBM Quantum · Nighthawk (nov 2025) · datos de la demo: AT&T/ORL Faces, ibm_marrakesh, Sigstore Rekor, drand",
    ]
    html(f'<div class="fade" style="margin-top:5vh;animation-delay:.8s;text-align:right"><div class="label">Fuentes</div>'
         + "".join(f'<div class="cite" style="margin-top:3px">{r}</div>' for r in refs) + "</div>")


RENDER = {
    "title": s_title, "panda": s_panda, "stop": s_stop, "glasses": s_glasses,
    "adversarial": s_adversarial, "defense": s_defense, "hole": s_hole, "quantum": s_quantum,
    "done": s_done, "built": s_built, "act1": s_act1, "act2": s_act2, "act3": s_act3,
    "where": s_where, "close": s_close,
}


# ----------------------------------------------------------- navegación

def go(delta: int) -> None:
    s = st.session_state
    steps = SLIDES[s.slide][2]
    if delta > 0:
        if s.step < steps - 1:
            s.step += 1
        elif s.slide < len(SLIDES) - 1:
            s.slide, s.step = s.slide + 1, 0
    else:
        if s.step > 0:
            s.step -= 1
        elif s.slide > 0:
            s.slide -= 1
            s.step = SLIDES[s.slide][2] - 1


def nav() -> None:
    s = st.session_state
    html('<div style="height:90px"></div>')
    bar = st.container(key="navbar")
    a, b, c = bar.columns([1, 4, 1])
    with a:
        st.button("Anterior", icon=":material/arrow_back:", key="nav_prev", width="stretch",
                  on_click=go, args=(-1,), disabled=s.slide == 0 and s.step == 0)
    with b:
        dots = "".join(
            f'<span title="{t}" style="display:inline-block;width:{22 if i == s.slide else 9}px;height:9px;'
            f'margin:0 3px;border-radius:9px;background:{P["q2"] if i == s.slide else (P["q"] if i < s.slide else P["line"])}">'
            f'</span>' for i, (_, t, _) in enumerate(SLIDES))
        html(f'<div style="text-align:center;padding-top:6px">{dots}<div class="mono" style="color:{P["sub"]};'
             f'font-size:12px;margin-top:6px">{s.slide + 1} / {len(SLIDES)} · {SLIDES[s.slide][1]}</div></div>')
    with c:
        last = s.slide == len(SLIDES) - 1 and s.step == SLIDES[s.slide][2] - 1
        st.button("Siguiente", icon=":material/arrow_forward:", key="nav_next", width="stretch",
                  on_click=go, args=(1,), disabled=last, type="primary")
    # Teclado y mando de presentaciones: pulsa los botones de navegación.
    components.html("""<script>
const d = window.parent.document;
if (!d.__pitchNav) { d.__pitchNav = true;
  d.addEventListener('keydown', (e) => {
    const t = e.target.tagName;
    if (t === 'INPUT' || t === 'TEXTAREA') return;
    let label = null;
    if (['ArrowRight', 'PageDown'].includes(e.key)) label = 'Siguiente';
    if (['ArrowLeft', 'PageUp'].includes(e.key)) label = 'Anterior';
    if (!label) return;
    const b = [...d.querySelectorAll('button')].find((x) => x.innerText.trim().endsWith(label));
    if (b && !b.disabled) { e.preventDefault(); b.click(); }
  });
}
</script>""", height=0)


def _jump() -> None:
    s = st.session_state
    s.slide, s.step = s.jump, 0


def main() -> None:
    st.set_page_config(page_title="¿De quién te fías?", page_icon=":material/shield:", layout="wide",
                       initial_sidebar_state="collapsed")
    html(CSS)
    s = st.session_state
    s.setdefault("slide", 0)
    s.setdefault("step", 0)
    with st.sidebar:
        st.markdown("**Presentador**")
        s["jump"] = s.slide
        st.selectbox("Ir a", range(len(SLIDES)), format_func=lambda i: f"{i + 1}. {SLIDES[i][1]}",
                     key="jump", on_change=_jump)
        st.toggle("Auditoría sin red (plan B)", key="offline_audit",
                  help="Si no hay red, audita sin consultar drand, Bitcoin ni IBM.")
        if st.button("Reiniciar la demo en directo"):
            for k in ("audit", "tamper", "tamper_kind"):
                s.pop(k, None)
            st.rerun()
    slide_id = SLIDES[s.slide][0]
    RENDER[slide_id](s.step)
    nav()


main()
