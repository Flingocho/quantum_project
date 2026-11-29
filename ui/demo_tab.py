"""Pestaña "Demo": la presentación en tres actos, muy visual.

1. Inicio: la IA se puede engañar (foto -> ataque -> el sistema se equivoca).
2. Nudo: la defensa usa azar y funciona... pero ese azar hay que creérselo.
3. Desenlace: el azar sale de un ordenador cuántico, se sella en público
   y cada decisión se puede auditar; si un insider lo manipula, se ve.

Arriba, siempre visible, una franja con el recorrido que se ilumina según
se avanza, para que en todo momento se vea qué está pasando.

Reutiliza las mismas piezas que el Bloque 3 (modelo con semilla fija,
ataque PGD, randomized smoothing, registro de decisiones de D26 y la
auditoría de `seed_management/inference_audit.py`). No cambia nada de
las otras pestañas.
"""

from __future__ import annotations

import copy
import io
import json
import secrets
import time
from datetime import datetime

import plotly.graph_objects as go
import streamlit as st
import torch

# Pareja fijada de antemano: con el modelo de la demo (semilla fija) el
# ataque engaña al modelo y la defensa recupera la identidad
# (demo_examples/: 200/200 votos). No se improvisa en directo.
SOURCE, TARGET = 34, 7
EPSILON, SIGMA, NUM_SAMPLES = 0.02, 0.045, 200

P = {
    "bg": "#0B0F19", "panel": "#141A29", "line": "#2A3247", "text": "#E7E9F3",
    "sub": "#8B93A7", "good": "#2ECC71", "bad": "#EF4444", "q": "#6C5CE7", "q2": "#22D3EE",
}
STAGES = [
    ("photo_camera", "Foto"),
    ("bug_report", "Ataque"),
    ("casino", "Defensa con azar"),
    ("blur_on", "Origen cuántico"),
    ("verified", "Auditoría"),
]
_KEYS = ("demo_attacked", "demo_attacked_pred", "demo_result", "demo_seed", "demo_real",
         "demo_record_msg", "demo_audit", "demo_tamper", "demo_tamper_kind")


# --------------------------------------------------------------------- HTML

def _html(s: str) -> None:
    st.markdown(s, unsafe_allow_html=True)


def _strip(reached: int) -> None:
    """Franja del recorrido: etapas alcanzadas en color, la actual resaltada."""
    cells = []
    for i, (icon, label) in enumerate(STAGES):
        on = i <= reached
        current = i == reached
        color = P["q2"] if current else (P["good"] if on else P["line"])
        cells.append(
            f'<div style="flex:1;min-width:110px;text-align:center;padding:10px 6px;border-radius:12px;'
            f'background:{P["panel"]};border:2px solid {color};opacity:{1 if on else 0.45}">'
            f'<div style="font-size:26px;line-height:1">{"●" if current else ("✓" if on else "○")}</div>'
            f'<div style="color:{P["text"]};font-weight:600;font-size:14px;margin-top:4px">{label}</div></div>'
        )
        if i < len(STAGES) - 1:
            cells.append(f'<div style="align-self:center;color:{P["sub"]};font-size:22px">→</div>')
    _html(f'<div style="display:flex;gap:6px;flex-wrap:wrap;margin:4px 0 18px">{"".join(cells)}</div>')


def _act(n: int, title: str, subtitle: str) -> None:
    _html(
        f'<div style="margin:22px 0 10px;padding:14px 18px;border-left:6px solid {P["q"]};'
        f'background:{P["panel"]};border-radius:8px">'
        f'<div style="color:{P["sub"]};font-size:13px;letter-spacing:.08em">ACTO {n}</div>'
        f'<div style="color:{P["text"]};font-size:26px;font-weight:700">{title}</div>'
        f'<div style="color:{P["sub"]};font-size:16px">{subtitle}</div></div>'
    )


def _verdict(ok: bool, title: str, detail: str = "") -> None:
    c = P["good"] if ok else P["bad"]
    _html(
        f'<div style="padding:14px 18px;border-radius:12px;border:2px solid {c};'
        f'background:{c}22;margin:8px 0">'
        f'<div style="color:{c};font-size:24px;font-weight:800">{"✓" if ok else "✗"} {title}</div>'
        f'<div style="color:{P["text"]};font-size:15px">{detail}</div></div>'
    )


def _card(title: str, lines: list[str], color: str) -> str:
    body = "".join(f'<div style="color:{P["text"]};font-size:13px">{ln}</div>' for ln in lines)
    return (
        f'<div style="flex:1;min-width:150px;padding:10px 12px;border-radius:10px;'
        f'background:{P["panel"]};border-top:4px solid {color}">'
        f'<div style="color:{color};font-weight:700;font-size:14px;margin-bottom:4px">{title}</div>{body}</div>'
    )


def _hhmmss(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%H:%M:%S UTC")


def _timeline(seed_audit: dict, entry: dict | None) -> None:
    """Cadena de custodia de la semilla y de la decisión, en orden."""
    from seed_management.drand_beacon import round_time

    a = seed_audit["audit_record"]
    tsa = sorted(t["gen_time"] for t in a["tsa_tokens"])
    cards = [
        _card("1 · Bitcoin", [f"bloque #{a['block_height']}", "elige el circuito"], P["sub"]),
        _card("2 · Ordenador cuántico", [a["backend_name"], f"enviado {_hhmmss(a['submitted_at'])}",
                                         f"XEB {a['xeb_score']:.2f}"], P["q"]),
        _card("3 · Sellado en público", ["FreeTSA + DigiCert", _hhmmss(tsa[-1]),
                                         f"Rekor #{a['rekor_entry']['log_index']}"], P["q2"]),
        _card("4 · drand", [f"ronda #{a['drand_round']}", f"salió {round_time(a['drand_round']).strftime('%H:%M:%S UTC')}",
                            "aún no existía al sellar"], P["q2"]),
        _card("5 · Semilla", ["mezcla de las tres fuentes", "secreta hasta usarse"], P["good"]),
    ]
    if entry:
        r = entry["record"]
        rk = entry.get("rekor_entry")
        cards.append(_card("6 · Decisión registrada", [f"decisión #{r['sequence']} · gana #{r['winning_label']}",
                                                       _hhmmss(r["decided_at"]),
                                                       f"Rekor #{rk['log_index']}" if rk else "no publicada"], P["good"]))
    arrow = f'<div style="align-self:center;color:{P["sub"]};font-size:20px">→</div>'
    _html(f'<div style="display:flex;gap:6px;flex-wrap:wrap;margin:8px 0">{arrow.join(cards)}</div>')


# Cada comprobación, dicha en llano para el público; el detalle técnico
# queda debajo, en pequeño.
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


def _checks(checks, delay: float = 0.0) -> None:
    """Lista de comprobaciones; con `delay`, aparecen una a una."""
    box = st.empty()
    rows = []
    for c in checks:
        icon, color = {True: ("✓", P["good"]), False: ("✗", P["bad"]), None: ("–", P["sub"])}[c.ok]
        rows.append(
            f'<div style="display:flex;gap:10px;padding:5px 0;border-bottom:1px solid {P["line"]}">'
            f'<div style="color:{color};font-weight:800;width:18px">{icon}</div>'
            f'<div><div style="color:{P["text"]};font-weight:600;font-size:16px">'
            f'{PLAIN.get(c.name, c.name)}</div>'
            f'<div style="color:{P["sub"]};font-size:12px">{c.name} · {c.detail}</div></div></div>'
        )
        box.markdown(f'<div style="padding:4px 10px;background:{P["panel"]};border-radius:10px">'
                     f'{"".join(rows)}</div>', unsafe_allow_html=True)
        if delay:
            time.sleep(delay)


# --------------------------------------------------------------- imágenes

def _big(png: bytes, size: int = 256) -> bytes:
    from PIL import Image

    img = Image.open(io.BytesIO(png)).resize((size, size), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _photo(col, png: bytes, caption: str) -> None:
    with col:
        st.image(_big(png), width="stretch")
        _html(f'<div style="text-align:center;color:{P["sub"]};font-size:14px">{caption}</div>')


def _votes_chart(result, true_label: int, target: int):
    votes = dict(result.votes_per_label)
    votes.setdefault(true_label, 0)
    votes.setdefault(target, 0)  # siempre visibles, aunque tengan 0 votos
    top = sorted(votes.items(), key=lambda kv: -kv[1])[:6]
    labels = [f"persona #{k}" for k, _ in top]
    colors = [P["good"] if k == true_label else P["bad"] if k == target else P["sub"] for k, _ in top]
    fig = go.Figure(go.Bar(x=labels, y=[v for _, v in top], marker_color=colors,
                           text=[v for _, v in top], textposition="outside"))
    fig.update_layout(height=260, margin=dict(l=10, r=10, t=30, b=10),
                      title=f"Votos de las {result.num_samples} copias",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      yaxis=dict(range=[0, result.num_samples * 1.15], showgrid=False),
                      xaxis=dict(type="category"),
                      font=dict(color=P["text"]))
    return fig


def _run_audit(entry: dict, *, online: bool, ibm: bool):
    """Ejecuta la auditoría en un proceso aparte: recalcular el XEB importa
    Qiskit, que en el mismo proceso que PyTorch y Streamlit revienta (por
    eso la interfaz ya ejecuta todo lo de Qiskit fuera, ver rcs_xeb/runner.py)."""
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    from seed_management import inference_log as il
    from seed_management.audit import Check

    root = Path(__file__).resolve().parent.parent
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(entry, f)
    cmd = [sys.executable, str(root / "seed_pool" / "verify_inference.py"), "--json",
           "--entry-file", f.name, "--log", str(il.INFERENCE_LOG_PATH),
           "--audits-dir", str(il.AUDITS_DIR), "--models-dir", str(il.MODELS_DIR),
           "--inputs-dir", str(il.INPUTS_DIR)]
    if not online:
        cmd.append("--offline")
    if not ibm:
        cmd.append("--no-ibm")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=str(root))
    Path(f.name).unlink(missing_ok=True)
    if proc.returncode != 0 and not proc.stdout.strip().startswith("{"):
        return [Check("auditoría", False, f"no se pudo ejecutar: {proc.stderr.strip()[-300:]}")]
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    return [Check(c["name"], c["ok"], c["detail"]) for c in out["checks"]]


# ------------------------------------------------------------------ actos

def render(model, images, labels, to_png, diff_png, record_inference) -> None:
    from dp_smoothing.attack import pgd_targeted_attack
    from dp_smoothing.smoothing import randomized_smoothing_predict
    from seed_management.drbg import HmacDrbg
    from seed_management.inference_log import HashingDrbg, next_seed_in_order
    from seed_management.store import SeedStore

    s = st.session_state
    top_l, top_r = st.columns([5, 1])
    with top_l:
        st.title("La IA se puede engañar. La cuántica hace verificable su defensa.")
    with top_r:
        if st.button("Reiniciar demo", icon=":material/restart_alt:", width="stretch", key="demo_reset"):
            for k in _KEYS:
                s.pop(k, None)
            st.rerun()

    reached = 0
    if s.get("demo_attacked") is not None:
        reached = 1
    if s.get("demo_result") is not None:
        reached = 3 if s.get("demo_real") else 2
    if s.get("demo_audit") is not None:
        reached = 4
    _strip(reached)

    idx = SOURCE * 10
    image = images[idx: idx + 1]
    model.eval()
    with torch.no_grad():
        clean_pred = int(model(image).argmax(dim=1))

    # ---------------------------------------------------------- ACTO 1
    _act(1, "Inicio: la IA se puede engañar",
         "Un sistema de control de acceso reconoce caras. Alteramos unos píxeles, invisibles al ojo.")
    c1, c2, c3 = st.columns(3)
    _photo(c1, to_png(image), f"Foto original · el sistema ve a la persona #{clean_pred}")
    if s.get("demo_attacked") is None:
        with c2:
            st.write("")
            if st.button("Atacar la foto", icon=":material/bug_report:", type="primary", width="stretch",
                         key="demo_attack"):
                with st.spinner("Calculando la perturbación..."):
                    attacked = pgd_targeted_attack(model, image, target_label=TARGET,
                                                   epsilon=EPSILON, alpha=EPSILON / 10, steps=50)
                    with torch.no_grad():
                        s["demo_attacked_pred"] = int(model(attacked).argmax(dim=1))
                    s["demo_attacked"] = attacked
                st.rerun()
        _verdict(True, f"Acceso concedido a la persona #{clean_pred}", "La foto es auténtica.")
        return

    attacked = s["demo_attacked"]
    _photo(c2, diff_png(image, attacked), "Lo que ha cambiado (amplificado: a simple vista no se ve)")
    _photo(c3, to_png(attacked), f"Foto atacada · el sistema ve a la persona #{s['demo_attacked_pred']}")
    _verdict(False, f"El sistema cree que es la persona #{s['demo_attacked_pred']}",
             "Misma cara para un humano. Para la IA, otra identidad: acceso concedido a quien no es.")

    # ---------------------------------------------------------- ACTO 2
    _act(2, "Nudo: la defensa funciona con azar",
         f"En vez de mirar la foto una vez, el sistema la mira {NUM_SAMPLES} veces con ruido aleatorio y vota.")
    store = SeedStore()
    nxt = next_seed_in_order(store)
    real = st.toggle(
        "Usar semilla cuántica real (gasta una de la reserva y registra la decisión en público)",
        value=False, key="demo_real_toggle", disabled=nxt is None,
        help="Apagado: ensayo con azar clásico, no gasta nada. Encendido: el modo del pitch.",
    )
    if s.get("demo_result") is None:
        if st.button("Activar la defensa: votar entre 200 copias con ruido", icon=":material/shield:",
                     type="primary", key="demo_defend"):
            with st.spinner("Generando el azar y votando..."):
                if real:
                    bits = store.consume(nxt["id"])
                    seed = {"real": True, **nxt}
                else:
                    bits = secrets.token_bytes(64)
                    seed = {"real": False}
                drbg = HashingDrbg(HmacDrbg(entropy=bits).generate)
                result = randomized_smoothing_predict(model, attacked, drbg.generate, sigma=SIGMA,
                                                      num_samples=NUM_SAMPLES, num_examples=6)
                if real:
                    s["demo_record_msg"] = record_inference(model, attacked, nxt["id"], nxt, store, result,
                                                            drbg, SIGMA, NUM_SAMPLES)
                s["demo_result"], s["demo_seed"], s["demo_real"] = result, seed, real
            st.rerun()
        return

    result, seed = s["demo_result"], s["demo_seed"]
    left, right = st.columns([3, 2])
    with left:
        st.caption(f"6 de las {NUM_SAMPLES} copias con ruido que ha votado el sistema")
        thumbs = st.columns(6)
        for col, img in zip(thumbs, result.example_noisy_images):
            col.image(_big(to_png(img), 128), width="stretch")
        st.plotly_chart(_votes_chart(result, SOURCE, TARGET), width="stretch", key="demo_votes")
    with right:
        if seed["real"]:
            a = seed["audit_record"]
            _html(_card("Azar de origen cuántico", [
                f"semilla {seed['id'][:8]}…",
                f"{seed['backend_name']} · XEB {seed['xeb_score']:.2f}",
                f"job IBM {a['job_id'][:12]}…",
                f"sellada y en Rekor #{a['rekor_entry']['log_index']}",
            ], P["q"]))
        else:
            _html(_card("Azar de ensayo (clásico)", [
                "no gasta la reserva", "no se registra", "en el pitch: activar la semilla real",
            ], P["sub"]))
        if s.get("demo_record_msg"):
            kind, msg = s["demo_record_msg"]
            (st.info if kind == "info" else st.warning)(msg)
    won = result.winning_label == SOURCE
    _verdict(won, f"La defensa recupera a la persona #{result.winning_label}" if won
             else f"Esta vez la defensa no basta: gana #{result.winning_label}",
             f"{result.winning_votes} de {NUM_SAMPLES} copias votan por ella.")
    _html(
        f'<div style="padding:14px 18px;border-radius:12px;border:2px dashed {P["bad"]};margin:14px 0">'
        f'<div style="color:{P["bad"]};font-size:20px;font-weight:700">¿Y si alguien trucara ese azar?</div>'
        f'<div style="color:{P["text"]};font-size:16px">Un insider que controle el generador puede hacerlo '
        f'predecible: la defensa caería y nadie lo notaría. Un ordenador clásico no puede demostrar que '
        f'su azar no estaba decidido de antemano.</div></div>'
    )

    # ---------------------------------------------------------- ACTO 3
    _act(3, "Desenlace: la cuántica hace verificable el azar",
         "El azar sale de un ordenador cuántico, se sella en público antes de usarse, "
         "y cada decisión queda registrada. Cualquiera puede comprobarlo.")
    from seed_management import inference_log as il

    log = il.load_log()
    entry = log[-1] if log else None
    if entry is None:
        st.info("Todavía no hay ninguna decisión real registrada: activa la semilla real y defiende.")
        return
    seed_path = il.AUDITS_DIR / f"{entry['record']['seed_id']}.json"
    if not seed_path.exists():
        st.warning(f"Falta la auditoría publicada de la semilla {entry['record']['seed_id'][:8]}….")
        return
    seed_audit = json.loads(seed_path.read_text())
    if not seed["real"]:
        st.caption(f"Has defendido en modo ensayo: se audita la última decisión real registrada "
                   f"(#{entry['record']['sequence']}).")
    st.subheader("De dónde salió el azar de esta decisión")
    _timeline(seed_audit, entry)

    if st.button("Auditar esta decisión", icon=":material/verified:", type="primary", key="demo_audit_btn"):
        with st.spinner("Auditando: sellos, Rekor, drand, Bitcoin, IBM y recálculo del voto..."):
            s["demo_audit"] = _run_audit(entry, online=True, ibm=True)
            s.pop("demo_tamper", None)
        s["demo_audit_animate"] = True
        st.rerun()

    if s.get("demo_audit") is not None:
        from seed_management.audit import audit_passed

        _checks(s["demo_audit"], delay=0.12 if s.pop("demo_audit_animate", False) else 0.0)
        ok = audit_passed(s["demo_audit"])
        _verdict(ok, "Auditoría superada" if ok else "La auditoría falla",
                 "Regenerando el azar desde la semilla, sale exactamente la misma decisión, "
                 "y todo estaba publicado antes de usarse." if ok else "")

        st.subheader("¿Y si un insider lo manipula?")
        kinds = {
            "Cambia el resultado de la decisión": "result",
            "Usa otro azar distinto al de la semilla": "noise",
            "Usa otra semilla que le conviene": "seed",
        }
        kind = st.radio("Manipulación", list(kinds), horizontal=True, label_visibility="collapsed",
                        key="demo_tamper_radio")
        if st.button("Manipular y volver a auditar", icon=":material/gpp_bad:", key="demo_tamper_btn"):
            forged = copy.deepcopy(entry)
            rec = forged["record"]
            if kinds[kind] == "result":
                rec["winning_label"] = TARGET
                rec["votes_per_label"] = {str(TARGET): rec["num_samples"]}
            elif kinds[kind] == "noise":
                rec["noise_sha256"] = "ab" * 32
            else:
                other = next((p.stem for p in il.AUDITS_DIR.glob("*.json") if p.stem != rec["seed_id"]), None)
                rec["seed_id"] = other or rec["seed_id"]
            # El insider recalcula el hash para que el registro parezca coherente.
            forged["record_sha256"] = il.record_digest(rec)
            with st.spinner("Auditando el registro manipulado..."):
                s["demo_tamper"] = _run_audit(forged, online=False, ibm=False)
                s["demo_tamper_kind"] = kind
            st.rerun()
        if s.get("demo_tamper") is not None:
            from seed_management.audit import audit_passed

            st.caption(f"Manipulación: {s['demo_tamper_kind']}")
            failed = [c for c in s["demo_tamper"] if c.ok is False]
            _checks([c for c in s["demo_tamper"] if c.ok is not None])
            _verdict(False, "Manipulación detectada",
                     "Lo delata: " + "; ".join(PLAIN.get(c.name, c.name).lower() for c in failed)
                     if failed else "")

        _html(
            f'<div style="margin:24px 0 8px;padding:18px 20px;border-radius:12px;background:{P["panel"]};'
            f'border:2px solid {P["q"]}">'
            f'<div style="color:{P["text"]};font-size:20px;font-weight:700">Un ordenador clásico solo puede '
            f'prometer que su azar es justo. Uno cuántico puede demostrarlo.</div>'
            f'<div style="color:{P["sub"]};font-size:15px;margin-top:6px">Hoy lo hacemos auditable sobre '
            f'hardware real de IBM. Con más qubits (~50-64, conectividad en rejilla), certificable sin '
            f'fiarse de quien opera el sistema.</div></div>'
        )
