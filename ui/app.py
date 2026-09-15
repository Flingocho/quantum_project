"""Interfaz visual del pipeline de randomness certificada.

Bloque 1 (RCS + XEB): genera un circuito, lo ejecuta y evalúa su calidad
de muestreo. Bloque 2 (DRBG + semillas): certifica una semilla a partir
de un resultado del Bloque 1 y la expande en ruido. Se ejecuta con:

    streamlit run ui/app.py

desde la raíz del proyecto (con el venv activado).

Todo el trabajo de Qiskit ocurre en un subproceso aparte (ver
`rcs_xeb/cli_worker.py` y `rcs_xeb/runner.py`) — este archivo nunca
importa ni ejecuta código de Qiskit directamente, solo muestra los datos
planos (JSON + imagen) que el subproceso devuelve. `seed_management/` y
`dp_smoothing/` no usan Qiskit en absoluto (ver AGENTS.md), así que sí
se importan y se llaman directamente aquí, sin pasar por un subproceso.

Estructura: cada bloque de la tesis (RCS+XEB, DRBG/semillas, DP-SGD +
smoothing) vive en su propio `st.container(border=True)`, para que se
vean como secciones independientes apiladas en la misma página a medida
que se van implementando.
"""

from __future__ import annotations

import base64
import math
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
from seed_management.extraction import (  # noqa: E402
    SeedExtractionError,
    extract_certified_seed,
)
from seed_management.store import (  # noqa: E402
    SeedAlreadyConsumedError,
    SeedStore,
)
from dp_smoothing.smoothing import randomized_smoothing_predict  # noqa: E402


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


@st.cache_resource(show_spinner="Entrenando el modelo de reconocimiento facial...")
def _cached_trained_model():
    from dp_smoothing.dataset import load_faces
    from dp_smoothing.model import FaceIdentityClassifier
    from dp_smoothing.train import evaluate_accuracy, train_classifier

    X_train, X_test, y_train, y_test = load_faces()
    model = FaceIdentityClassifier()
    train_classifier(model, X_train, y_train, epochs=200, lr=1e-2)
    test_accuracy = evaluate_accuracy(model, X_test, y_test)
    return model, test_accuracy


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


@st.cache_data(show_spinner="Calculando el estado del qubit...")
def _cached_bloch_payload(steps_key: tuple[tuple[str, float], ...]) -> dict:
    steps = [{"axis": axis, "angle": angle} for axis, angle in steps_key]
    return run_bloch_isolated(steps)


@st.cache_data(show_spinner="Redibujando el circuito...")
def _cached_circuit_image(num_qubits: int, depth: int, seed: int, color_mode: str) -> dict:
    return run_circuit_image_isolated(num_qubits, depth, seed, color_mode)


st.set_page_config(
    page_title="Randomness certificada",
    page_icon="🔬",
    layout="wide",
)

st.title("🔬 Randomness certificada sobre hardware de IBM")
st.caption(
    "Aleatoriedad certificada por un ordenador cuántico de IBM, usada "
    "como fuente de ruido para privacidad diferencial (entrenamiento) y "
    "robustez certificada (inferencia) en un modelo de IA."
)

# ---------------------------------------------------------------------
# Controles (barra lateral) — siempre visibles, sean cuales sean los
# bloques que haya renderizados en el cuerpo de la página.
# ---------------------------------------------------------------------
with st.sidebar:
    st.header("Parámetros del circuito")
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
            "Bitcoin minado — nadie pudo elegirlo ni predecirlo de "
            "antemano (el coste del proof-of-work lo garantiza), y "
            "cualquiera puede recalcular el mismo hash y verificar que el "
            "circuito no se eligió a conveniencia."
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

    run_clicked = st.button("▶️ Generar y ejecutar circuito", type="primary", width='stretch')

# =======================================================================
# BLOQUE 1 — Random Circuit Sampling (RCS) + Cross-Entropy Benchmarking
# =======================================================================
with st.container(border=True):
    st.header("Bloque 1 — Random Circuit Sampling (RCS) + Cross-Entropy Benchmarking (XEB)")
    st.caption(
        "Random Circuit Sampling + Cross-Entropy Benchmarking. Todo "
        "corriendo en simulador; el backend es intercambiable por "
        "hardware real más adelante sin cambiar este flujo."
    )

    with st.expander("¿Qué estoy viendo en esta sección?", icon="💡"):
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
            más adelante, se convertirán en la semilla certificada
            (Bloque 2).
            """
        )

    with st.expander("🔵 Esfera de Bloch — qué le hace cada rotación a un qubit", icon="🔵"):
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
            add_step = st.button("➕ Aplicar rotación", width='stretch')
            reset_steps = st.button("↺ Reiniciar a |0⟩", width='stretch')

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
            "**Generar y ejecutar circuito**."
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
                f"🔗 Circuito derivado del bloque de Bitcoin **#{block_height}** "
                f"(hash `{block_hash[:16]}…{block_hash[-8:]}`) — nadie pudo elegir "
                f"ni predecir este circuito de antemano. Verificable en "
                f"[blockstream.info/block/{block_hash[:12]}…](https://blockstream.info/block/{block_hash})."
            )
        else:
            st.info(
                f"Semilla manual `{payload['seed_used']}` — solo para desarrollo, "
                "no auditable públicamente. Usa 'Hash de blockchain' en la barra "
                "lateral para el modo auditable."
            )

        # -----------------------------------------------------------------
        # Paso 1 — circuito generado
        # -----------------------------------------------------------------
        st.subheader("1. Circuito RCS generado")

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
        st.subheader("2. Resultados de la ejecución")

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
        st.subheader("3. Calidad de la aleatoriedad — XEB score")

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
                    "profundidad (ver sección de abajo)."
                )
            elif xeb_score < 0.3:
                st.error(
                    "Score cercano a 0: la salida es prácticamente indistinguible "
                    "de ruido uniforme — no serviría como fuente de semilla."
                )
            else:
                st.success(
                    "Score razonablemente cercano a 1: buena evidencia de calidad "
                    "de muestreo cuántico."
                )

        with st.expander(
            "📐 ¿Qué es exactamente el XEB score? (fórmula y comparación con Google)", icon="📐"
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
            "¿Por qué importa la profundidad? (barrido de profundidad)", icon="📈"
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
            sweep_clicked = st.button("Ejecutar barrido de profundidad (mismo nº de qubits)")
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
with st.container(border=True):
    st.header("Bloque 2 — DRBG (HMAC_DRBG) + gestión de semillas")
    st.caption(
        "Convierte el resultado certificado del Bloque 1 en una semilla "
        "reutilizable, y la expande en el volumen de ruido que "
        "necesitarán los módulos de IA, sin volver a tocar el circuito "
        "cuántico por cada bit."
    )

    with st.expander("¿Qué estoy viendo en esta sección?", icon="💡"):
        st.markdown(
            """
            El Bloque 1 da un puñado de bits genuinamente aleatorios,
            pero carísimos de producir — cada bit nuevo exigiría ejecutar
            otro circuito cuántico. Aquí se resuelve ese problema:

            1. **Certificar una semilla**: se toman los bitstrings
               observados en el Bloque 1 y, si su XEB score pasa el
               control de calidad, se convierten en 512 bits de
               entropía — la "semilla certificada". No confundir con la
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
    # Paso 1 — certificar una semilla (requiere un resultado del Bloque 1)
    # -------------------------------------------------------------
    st.subheader("1. Certificar una semilla desde el resultado del Bloque 1")

    payload = st.session_state.get("payload")
    if payload is None:
        st.info(
            "Genera y ejecuta un circuito en el Bloque 1 para poder "
            "certificar una semilla a partir de ese resultado. La "
            "reserva de abajo funciona igualmente sin eso."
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
                    "dentro del rango aceptable [0.5, 1.5], se puede certificar."
                )
            else:
                st.caption(
                    f"XEB score del último resultado: **{xeb_score:.3f}** — "
                    "**fuera** del rango aceptable [0.5, 1.5], no se puede "
                    "certificar (prueba a subir la profundidad en el Bloque 1)."
                )
        with col_button:
            certify_clicked = st.button(
                "🔒 Certificar semilla", width='stretch', disabled=not in_range
            )

        if certify_clicked:
            try:
                certified = extract_certified_seed(
                    counts=payload["counts"],
                    xeb_score=xeb_score,
                    num_qubits=num_qubits,
                    depth=depth,
                    backend_name="aer_simulator",
                    circuit_seed_source=payload["seed_source"],
                )
                SeedStore().save(certified)
                st.success(
                    f"Semilla certificada y guardada en la reserva (cifrada) "
                    f"— id `{certified.id[:8]}…`, {certified.num_bits} bits."
                )
            except SeedExtractionError as exc:
                st.error(f"No se pudo certificar: {exc}")

    # -------------------------------------------------------------
    # Paso 2 — reserva de semillas (siempre visible, no depende de
    # haber generado nada nuevo en el Bloque 1 en esta sesión).
    # -------------------------------------------------------------
    st.subheader("2. Reserva de semillas (cifrada en disco)")

    # Mensajes "flash": consumir/borrar fuerza un st.rerun() para que la
    # tabla de abajo refleje el nuevo estado al instante (sin este
    # truco, la tabla ya se habría dibujado con el estado viejo antes de
    # que el botón pulsado llegara a ejecutarse).
    if "consume_result_msg" in st.session_state:
        st.success(st.session_state.pop("consume_result_msg"))
    if "delete_result_msg" in st.session_state:
        st.info(st.session_state.pop("delete_result_msg"))

    store = SeedStore()
    seeds_meta = sorted(store.list_metadata(), key=lambda m: m["created_at"], reverse=True)

    if not seeds_meta:
        st.info("Todavía no hay semillas en la reserva.")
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
            row[6].text("✅ gastada" if m["consumed"] else "🟢 disponible")
            if row[7].button("🗑️", key=f"delete_{m['id']}", help="Borrar esta semilla permanentemente"):
                store.delete(m["id"])
                st.session_state["delete_result_msg"] = (
                    f"Semilla `{m['id'][:8]}…` borrada de la reserva."
                )
                st.rerun()

        # -----------------------------------------------------------
        # Paso 3 — consumir una semilla y expandirla con el DRBG
        # -----------------------------------------------------------
        st.subheader("3. Consumir una semilla y generar ruido")

        with st.expander("🔁 ¿Qué es HMAC_DRBG y cómo expande la semilla?", icon="🔁"):
            st.markdown(
                """
                **Qué es un DRBG.** Un *Deterministic Random Bit
                Generator* toma una semilla de entropía real — aquí, los
                512 bits certificados en el Bloque 2 — y la expande en un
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
                "Instantiate(semilla):  # al certificar/cargar la semilla\n"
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
                  una semilla certificada concreta.
                - **Resistencia a "backtracking"**: aunque alguien
                  capturase el estado (`K`, `V`) en un momento dado, no
                  podría reconstruir el ruido generado en llamadas
                  *anteriores* — cada `Generate` destruye la posibilidad
                  de recuperar el pasado.
                - Bajo la seguridad de HMAC-SHA-256 (nadie la ha roto
                  hasta la fecha), el flujo de salida es
                  computacionalmente indistinguible de aleatorio genuino
                  para quien no conozca la semilla.

                **La expansión en números.** De los 512 bits certificados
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
            consume_clicked = st.button("⚡ Consumir y generar ruido")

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
                        "ejecución — nunca se reutiliza."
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

# =======================================================================
# BLOQUE 3 — Randomized Smoothing: el ataque y la defensa
# =======================================================================
with st.container(border=True):
    st.header("Bloque 3 — Randomized Smoothing: el ataque y la defensa")
    st.caption(
        "Un clasificador de identidades al que se engaña con una "
        "perturbación adversaria dirigida — y que randomized smoothing "
        "defiende, consumiendo el ruido certificado del Bloque 2."
    )

    with st.expander("¿Qué estoy viendo en esta sección?", icon="💡"):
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
               certificado del Bloque 2, que neutraliza esa perturbación.

            El dataset y el escenario son deliberadamente ilustrativos —
            ninguna identidad es una persona pública real (ver D9).
            """
        )

    st.subheader("0. El dataset — AT&T/ORL Faces")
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
    st.subheader("1. El modelo base")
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
            st.success("✅ Clasificación correcta — el modelo reconoce a esta identidad.")
        else:
            st.error("❌ El modelo ya se equivoca sin ningún ataque.")

    # -------------------------------------------------------------
    # Paso 2 — el ataque: infectando la foto
    # -------------------------------------------------------------
    st.subheader("2. El ataque — infectando la foto")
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
    attack_clicked = st.button("🦠 Infectar la foto", type="primary")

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
                f"|después − antes|, normalizado (real ≤ epsilon={shown_epsilon:.3f})",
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
                f"🦠 Ataque exitoso: la misma cara ahora se clasifica como "
                f"**Identidad #{attacked_pred}** en vez de "
                f"**Identidad #{picked_identity}** — con epsilon={shown_epsilon:.2f}, "
                "un cambio que a simple vista sigue siendo la misma persona."
            )
        else:
            st.warning(
                f"El ataque no alcanzó la identidad objetivo (#{shown_target}) esta "
                f"vez — quedó en #{attacked_pred}. Prueba a subir epsilon."
            )

        # -------------------------------------------------------------
        # Paso 3 — la defensa: randomized smoothing
        # -------------------------------------------------------------
        st.subheader("3. La defensa — randomized smoothing")
        st.markdown(
            "Defendemos la foto infectada votando entre muchas copias con "
            "ruido Gaussiano añadido. Ese ruido **no es genérico**: sale del "
            "DRBG del Bloque 2, sembrado con una semilla certificada real de "
            "la reserva — el cierre del círculo completo del proyecto."
        )

        if "dp_noise_result_msg" in st.session_state:
            st.success(st.session_state.pop("dp_noise_result_msg"))

        defense_store = SeedStore()
        defense_seeds_meta = sorted(
            defense_store.list_metadata(), key=lambda m: m["created_at"], reverse=True
        )
        defense_unconsumed = [m for m in defense_seeds_meta if not m["consumed"]]

        if not defense_unconsumed:
            st.info(
                "No hay semillas disponibles en la reserva del Bloque 2 para "
                "generar el ruido de defensa. Sube al Bloque 2 y certifica "
                "una semilla primero."
            )
        else:
            defense_options = {
                f"{m['id'][:8]}… (XEB {m['xeb_score']:.3f})": m["id"] for m in defense_unconsumed
            }
            defense_selected_label = st.selectbox(
                "Semilla certificada a consumir para generar el ruido de defensa",
                options=list(defense_options),
            )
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

            defend_clicked = st.button("🛡️ Defender con randomized smoothing", type="primary")

            if defend_clicked:
                defense_seed_id = defense_options[defense_selected_label]
                defense_seed_meta = next(
                    m for m in defense_unconsumed if m["id"] == defense_seed_id
                )
                with st.spinner(
                    f"Consumiendo la semilla `{defense_seed_id[:8]}…` y votando "
                    f"entre {defense_num_samples} copias ruidosas..."
                ):
                    defense_bits = defense_store.consume(defense_seed_id)
                    defense_drbg = HmacDrbg(entropy=defense_bits)
                    smoothing_result = randomized_smoothing_predict(
                        dp_model,
                        attacked_state,
                        defense_drbg.generate,
                        sigma=defense_sigma,
                        num_samples=defense_num_samples,
                        num_examples=1,
                    )
                st.session_state["dp_smoothing_result"] = smoothing_result
                st.session_state["dp_smoothing_seed_meta"] = defense_seed_meta
                st.session_state["dp_smoothing_params"] = (
                    picked_idx,
                    defense_seed_id,
                    defense_sigma,
                    defense_num_samples,
                )
                st.session_state["dp_noise_result_msg"] = (
                    f"Semilla `{defense_seed_id[:8]}…` consumida (marcada como "
                    "gastada) para generar el ruido de defensa."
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

            st.info(
                f"🔑 Semilla certificada usada: `{used_seed_id[:8]}…` "
                f"(XEB score {smoothing_seed_meta['xeb_score']:.3f}, certificada "
                f"el {smoothing_seed_meta['created_at'][:19]}) — sembró el DRBG "
                f"del Bloque 2 que generó el ruido de las "
                f"{used_num_samples} copias."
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
                    f"🛡️ Defensa exitosa: el voto mayoritario "
                    f"({smoothing_result.winning_votes}/{smoothing_result.num_samples}) "
                    f"vuelve a ser **Identidad #{picked_identity}** — la correcta — "
                    "pese a que la foto seguía infectada."
                )
            elif smoothing_result.winning_label == shown_target:
                st.error(
                    f"El ataque sigue funcionando pese al ruido: el voto "
                    f"mayoritario sigue siendo la identidad objetivo del "
                    f"atacante (#{shown_target}). Prueba a subir sigma."
                )
            else:
                st.warning(
                    f"El ruido rompe el ataque, pero el voto mayoritario "
                    f"(#{smoothing_result.winning_label}) tampoco es la "
                    "identidad correcta — prueba a bajar sigma (puede que el "
                    "ruido ya esté degradando la clasificación por sí solo)."
                )
