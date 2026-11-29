"""Prueba de humo de la interfaz Streamlit.

Cubre específicamente la regresión documentada en docs/modules/rcs_xeb.md: el
núcleo en Rust de Qiskit puede crashear (segmentation fault) si se
ejecuta fuera del hilo principal, que es donde Streamlit corre el script
de la interfaz. La solución (rcs_xeb/cli_worker.py + runner.py) aísla ese
trabajo en un subproceso — este test simula los clics reales de un
usuario a través de `streamlit.testing.v1.AppTest` para detectar si esa
regresión reaparece.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parent.parent / "ui" / "app.py")


@pytest.fixture
def isolated_seed_store(tmp_path, monkeypatch):
    """Redirige el store cifrado del Bloque 2 a un directorio temporal —
    ningún test debe leer ni escribir en la reserva real de desarrollo.
    Devuelve el directorio, por si un test quiere pre-poblarlo.
    """
    import seed_management.store as store_module

    monkeypatch.setattr(store_module, "_DEFAULT_STORE_DIR", tmp_path / "seed_store")
    monkeypatch.setattr(store_module, "_DEFAULT_KEY_FILE", tmp_path / "seed_store_key")
    # Registro de decisiones (D26) también aislado, y sin publicar nunca en
    # Rekor desde los tests.
    import seed_management.inference_log as il

    for name, sub in (("INFERENCE_LOG_PATH", "inference_log.json"), ("MODELS_DIR", "models"),
                      ("INPUTS_DIR", "inputs"), ("AUDITS_DIR", "audits")):
        monkeypatch.setattr(il, name, tmp_path / sub)
    monkeypatch.setenv("INFERENCE_REKOR_INSTANCE", "none")
    return tmp_path


def test_generate_and_run_circuit_no_crash():
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception

    at.sidebar.button[0].click().run(timeout=120)
    assert not at.exception
    assert len(at.get("plotly_chart")) == 1  # histograma de bitstrings.
    # La Introducción es un carrusel de pasos (st.session_state
    # ["intro_step"]): en el paso inicial (portada) no aporta ninguna
    # imagen — las fotos de los 3 casos y los diagramas se generan como
    # HTML (crossfade) o solo se montan al navegar a su paso. Quedan:
    # teaser del caso de uso + diagrama de vectores de ataque (Resumen) +
    # esfera de Bloch + diagrama del circuito generado + grid del
    # dataset + foto seleccionada por defecto en el Bloque 3 + foto original
    # del acto 1 de la pestaña Demo.
    assert len(at.image) == 7


def test_public_seed_source_no_crash():
    # Requiere conexión a internet (consulta el hash de blockchain real).
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)

    radio = at.sidebar.radio[0]
    radio.set_value("Hash de blockchain (auditable)").run(timeout=60)
    at.sidebar.button[0].click().run(timeout=60)

    assert not at.exception
    assert "blockstream.info" in "".join(a.value for a in at.success)


def test_depth_sweep_no_crash():
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    at.sidebar.button[0].click().run(timeout=120)

    sweep_button = next(b for b in at.button if "barrido" in b.label)
    sweep_button.click().run(timeout=180)

    assert not at.exception
    # histograma + línea del barrido de profundidad.
    assert len(at.get("plotly_chart")) == 2


def test_circuit_color_modes_no_crash():
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    at.sidebar.button[0].click().run(timeout=120)
    assert not at.exception

    color_radio = next(r for r in at.radio if "Resaltar" in str(r.options))
    for label in (
        "Resaltar solo CNOT (ver el patrón ajedrez)",
        "Resaltar todo menos CNOT",
        "Normal",
    ):
        color_radio.set_value(label).run(timeout=30)
        assert not at.exception
        color_radio = next(r for r in at.radio if "Resaltar" in str(r.options))

    # Introducción en el paso inicial (0 imágenes, ver test de arriba) +
    # teaser del caso de uso + diagrama de vectores de ataque (Resumen) +
    # esfera de Bloch + diagrama del circuito + grid del dataset + foto
    # seleccionada por defecto en el Bloque 3 + foto original del acto 1 de
    # la pestaña Demo.
    assert len(at.image) == 7


def _bloch_metrics(at) -> dict:
    return {m.label: m.value for m in at.metric if "medir" in m.label}


def test_bloch_sphere_no_crash():
    # No depende de haber generado un circuito del Bloque 1 primero: la
    # sección de Bloch debe mostrar la esfera (estado |0⟩) desde la carga
    # inicial de la página, sin necesidad de aplicar ninguna rotación.
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception
    # Introducción en el paso inicial (0 imágenes) + teaser del caso de
    # uso + diagrama de vectores de ataque (Resumen) + esfera de Bloch +
    # grid del dataset + foto seleccionada (Bloque 3, todas siempre
    # visibles) — sin diagrama de circuito porque no se ha generado
    # ninguno en este test. Más la foto original del acto 1 de la pestaña Demo.
    assert len(at.image) == 6
    assert _bloch_metrics(at) == {"P(medir 0)": "1.000", "P(medir 1)": "0.000"}

    apply_button = next(b for b in at.button if "Aplicar" in b.label)
    apply_button.click().run(timeout=60)
    assert not at.exception
    assert len(at.image) == 6
    assert _bloch_metrics(at) == {"P(medir 0)": "0.500", "P(medir 1)": "0.500"}

    # encadenar una segunda rotación no debe romper nada
    apply_button = next(b for b in at.button if "Aplicar" in b.label)
    apply_button.click().run(timeout=60)
    assert not at.exception

    # "Reiniciar a |0⟩" de Bloch, no "Reiniciar demo" de la pestaña Demo.
    reset_button = next(b for b in at.button if "Reiniciar a" in b.label)
    reset_button.click().run(timeout=30)
    assert not at.exception
    assert len(at.image) == 6
    assert _bloch_metrics(at) == {"P(medir 0)": "1.000", "P(medir 1)": "0.000"}


def test_intro_step_navigation_and_reveals_no_crash():
    # La Introducción es un carrusel de "slides" sobre
    # st.session_state["intro_step"] (no un scroll vertical continuo):
    # cada paso solo renderiza su propio contenido. La portada (paso 0)
    # no tiene barra de navegación, solo el botón "Comenzar" — la barra
    # Anterior/Siguiente (solo arriba, sin duplicado abajo) aparece a
    # partir del paso 1. Los 3 casos interactivos (panda/señal/rostro)
    # muestran la foto "pregunta" y, al pulsar el botón, funden esa foto
    # en la respuesta con un crossfade CSS embebido en un st.markdown —
    # no crean un st.image nuevo, así que el conteo de imágenes no
    # cambia al revelar.
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception
    assert not any(b.key == "intro_nav_prev_top" for b in at.button)

    start_button = next(b for b in at.button if b.key == "intro_start_btn")
    start_button.click().run(timeout=30)
    assert not at.exception
    assert at.session_state["intro_step"] == 1

    reveal_btn_keys = ("intro_reveal_panda_btn", "intro_reveal_stop_btn", "intro_reveal_glasses_btn")
    reveal_state_keys = ("intro_reveal_panda", "intro_reveal_stop", "intro_reveal_glasses")

    # Caso 1 (panda) ya visible en el paso 1 — revelarlo antes de seguir.
    reveal_button = next(b for b in at.button if b.key == reveal_btn_keys[0])
    reveal_button.click().run(timeout=30)
    assert not at.exception
    assert at.session_state[reveal_state_keys[0]] is True

    for step in range(2, 7):
        next_top = next(b for b in at.button if b.key == "intro_nav_next_top")
        next_top.click().run(timeout=30)
        assert not at.exception
        assert at.session_state["intro_step"] == step

        if step <= 3:
            reveal_button = next(b for b in at.button if b.key == reveal_btn_keys[step - 1])
            reveal_button.click().run(timeout=30)
            assert not at.exception
            assert at.session_state[reveal_state_keys[step - 1]] is True

    next_top = next(b for b in at.button if b.key == "intro_nav_next_top")
    assert next_top.disabled  # último paso, no hay más "siguiente".
    assert any(b.key == "intro_start_demo_btn" for b in at.button)  # CTA final del carrusel.

    # volver atrás no debe deshacer los reveals ya fijados.
    prev_top = next(b for b in at.button if b.key == "intro_nav_prev_top")
    prev_top.click().run(timeout=30)
    assert not at.exception
    assert at.session_state["intro_step"] == 5
    assert all(at.session_state[k] is True for k in reveal_state_keys)


def test_block2_validate_and_consume_seed_no_crash(isolated_seed_store):
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)

    # depth=20 para que el XEB del circuito ideal converja cerca de 1.0
    # y quede dentro del rango válido [0.5, 1.5] de forma fiable.
    depth_slider = next(s for s in at.sidebar.slider if "Profundidad" in s.label)
    depth_slider.set_value(20).run(timeout=30)
    at.sidebar.button[0].click().run(timeout=60)
    assert not at.exception

    validate_button = next(b for b in at.button if "Validar" in b.label)
    assert not validate_button.disabled, "XEB score debería estar dentro de rango con depth=20"
    validate_button.click().run(timeout=30)
    assert not at.exception
    assert any("validada por XEB y guardada" in s.value for s in at.success)

    consume_button = next(b for b in at.button if "Consumir" in b.label)
    consume_button.click().run(timeout=30)
    assert not at.exception
    assert any("consumida" in s.value for s in at.success)

    # la única semilla ya se gastó: no debe quedar ningún botón para
    # consumir, y debe verse el aviso de reserva agotada.
    assert not any("Consumir" in b.label for b in at.button)
    assert any("ya están gastadas" in c.value for c in at.caption)

    # el ruido generado en ese último consumo debe seguir visible aunque
    # la reserva haya quedado vacía (regresión: la sección de mostrar el
    # ruido vivía dentro de la rama "hay semillas disponibles", así que
    # desaparecía justo al consumir la última).
    assert len(at.code) > 0
    assert len(at.get("plotly_chart")) >= 1


def test_block2_reserve_visible_without_generating_new_circuit(isolated_seed_store):
    # Pre-poblar la reserva directamente (simulando una semilla guardada
    # en una sesión anterior), sin pasar por el Bloque 1 en absoluto.
    from seed_management.extraction import extract_xeb_validated_seed
    from seed_management.store import SeedStore

    seed = extract_xeb_validated_seed(
        {"0101": 500, "1010": 480}, 1.02, 4, 20, "aer_simulator", "manual"
    )
    SeedStore().save(seed)

    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception

    # la reserva y el botón de consumir deben estar disponibles aunque
    # no se haya generado ningún circuito en esta sesión.
    assert any("delete_" in str(b.key) for b in at.button if b.key)
    assert any("Consumir" in b.label for b in at.button)
    assert any("Genera y ejecuta un circuito" in i.value for i in at.info)


def test_block2_delete_seed_no_crash(isolated_seed_store):
    from seed_management.extraction import extract_xeb_validated_seed
    from seed_management.store import SeedStore

    seed = extract_xeb_validated_seed(
        {"0101": 500, "1010": 480}, 1.02, 4, 20, "aer_simulator", "manual"
    )
    SeedStore().save(seed)

    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)

    delete_button = next(b for b in at.button if b.key and "delete_" in str(b.key))
    delete_button.click().run(timeout=30)
    assert not at.exception
    assert any("borrada de la reserva" in i.value for i in at.info)
    assert not any(b.key and "delete_" in str(b.key) for b in at.button)


def test_block3_model_prediction_and_attack_no_crash():
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=90)  # entrena el modelo, tarda unos segundos
    assert not at.exception

    # el modelo ya predice algo sobre la foto seleccionada por defecto,
    # sin ninguna interacción del usuario.
    assert any("Predicción del modelo" in m.label for m in at.metric)

    attack_button = next(b for b in at.button if "Infectar" in b.label)
    attack_button.click().run(timeout=90)
    assert not at.exception
    # el ataque debe reportar éxito o al menos no crashear — el mensaje
    # exacto (éxito/fallo) depende de la foto por defecto, no lo fijamos.
    assert any("Ataque exitoso" in e.value for e in at.error) or any(
        "no alcanzó" in w.value for w in at.warning
    )

    # alternar el estilo del patrón de ruido (color vs escala de grises)
    # no debe crashear ni requerir repetir el ataque.
    style_radio = next(r for r in at.radio if "ruido" in r.label)
    style_radio.set_value("Escala de grises").run(timeout=30)
    assert not at.exception
    style_radio = next(r for r in at.radio if "ruido" in r.label)
    style_radio.set_value("Con color (inferno)").run(timeout=30)
    assert not at.exception


def test_block3_full_pipeline_validate_attack_defend_no_crash(isolated_seed_store):
    # El flujo completo que cierra el círculo del proyecto: validar
    # una semilla real (Bloque 2), atacar una foto (Bloque 3 paso 2), y
    # defenderla con randomized smoothing consumiendo esa semilla
    # (Bloque 3 paso 3).
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=90)

    depth_slider = next(s for s in at.sidebar.slider if "Profundidad" in s.label)
    depth_slider.set_value(20).run(timeout=30)
    at.sidebar.button[0].click().run(timeout=60)
    assert not at.exception

    validate_button = next(b for b in at.button if "Validar" in b.label)
    assert not validate_button.disabled
    validate_button.click().run(timeout=30)
    assert not at.exception
    assert any("validada por XEB y guardada" in s.value for s in at.success)

    attack_button = next(b for b in at.button if "Infectar" in b.label)
    attack_button.click().run(timeout=90)
    assert not at.exception

    # Modo ensayo es el valor por defecto (no consume la reserva) — este
    # test cierra el círculo real (validar -> consumir), así que cambia
    # explícitamente a modo Real antes de defender.
    demo_mode_radio = next(r for r in at.radio if "Modo de esta demostración" in r.label)
    real_mode_option = next(o for o in demo_mode_radio.options if o.startswith("🔴"))
    demo_mode_radio.set_value(real_mode_option).run(timeout=30)
    assert not at.exception

    # La semilla que acaba de validar el Bloque 2 es de simulador: el modo
    # Real no debe ofrecerla como si fuera de hardware.
    assert not any("Semilla que se consumirá" in c.value for c in at.caption)
    assert any("hardware real de IBM" in i.value for i in at.info)

    # Se añade a la reserva aislada una semilla etiquetada como de hardware
    # (sintética: el test no toca IBM) y esa sí debe poder consumirse.
    from seed_management.extraction import extract_xeb_validated_seed
    from seed_management.store import SeedStore

    SeedStore().save(extract_xeb_validated_seed(
        {"0110": 500, "1001": 480, "0000": 20}, xeb_score=0.7, num_qubits=4, depth=16,
        backend_name="ibm_marrakesh", circuit_seed_source="bitcoin",
        audit_record={"commitment_sha256": "00" * 32},
    ))
    at.run(timeout=30)
    assert not at.exception
    assert any("Semilla que se consumirá" in c.value and "ibm_marrakesh" in c.value for c in at.caption)

    defend_button = next(b for b in at.button if "Defender" in b.label)
    assert not defend_button.disabled, "debería haber una semilla de hardware disponible"
    defend_button.click().run(timeout=90)
    assert not at.exception
    assert any("Semilla validada por XEB usada" in i.value for i in at.info)
    # La decisión queda registrada (D26), en local porque los tests no
    # publican en Rekor.
    import json

    log = json.loads((isolated_seed_store / "inference_log.json").read_text())
    assert len(log) == 1 and log[0]["record"]["sequence"] == 1
    assert log[0]["rekor_entry"] is None
    assert any("registrada en local" in w.value for w in at.warning)
    # tres desenlaces posibles del voto de smoothing, cada uno en su
    # propio tipo de mensaje — basta con que aparezca alguno.
    assert (
        any("Defensa exitosa" in s.value for s in at.success)
        or any("El ataque sigue funcionando" in e.value for e in at.error)
        or any("tampoco es la" in w.value for w in at.warning)
    )


def test_block3_rehearsal_mode_does_not_consume_reserve(isolated_seed_store):
    # 8ª revisión externa: "modo ensayo" pedido explícitamente para poder
    # ensayar el pitch sin gastar semillas reales de la reserva. Por
    # defecto (sin tocar el radio de modo) debe quedarse en Ensayo.
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=90)

    depth_slider = next(s for s in at.sidebar.slider if "Profundidad" in s.label)
    depth_slider.set_value(20).run(timeout=30)
    at.sidebar.button[0].click().run(timeout=60)
    assert not at.exception

    validate_button = next(b for b in at.button if "Validar" in b.label)
    validate_button.click().run(timeout=30)
    assert not at.exception

    from seed_management.store import SeedStore

    unconsumed_before = sum(1 for m in SeedStore().list_metadata() if not m["consumed"])
    assert unconsumed_before == 1

    attack_button = next(b for b in at.button if "Infectar" in b.label)
    attack_button.click().run(timeout=90)
    assert not at.exception

    demo_mode_radio = next(r for r in at.radio if "Modo de esta demostración" in r.label)
    assert demo_mode_radio.value.startswith("🎭"), "el modo por defecto debe ser Ensayo"

    defend_button = next(b for b in at.button if "Defender" in b.label)
    defend_button.click().run(timeout=60)
    assert not at.exception
    assert any("Semilla de **ensayo** usada" in w.value for w in at.warning)

    unconsumed_after = sum(1 for m in SeedStore().list_metadata() if not m["consumed"])
    assert unconsumed_after == unconsumed_before, (
        "el modo ensayo no debe consumir ninguna semilla de la reserva real"
    )


def test_block3_eot_adaptive_attack_button_no_crash(isolated_seed_store):
    # El ataque adaptativo (EOT-PGD, paso 3b) pedido en varias revisiones
    # externas — verifica que corre sin crashear tras un ciclo normal de
    # ataque + defensa, en modo ensayo (más rápido, no toca la reserva).
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=90)

    depth_slider = next(s for s in at.sidebar.slider if "Profundidad" in s.label)
    depth_slider.set_value(20).run(timeout=30)
    at.sidebar.button[0].click().run(timeout=60)
    assert not at.exception

    validate_button = next(b for b in at.button if "Validar" in b.label)
    validate_button.click().run(timeout=30)
    assert not at.exception

    attack_button = next(b for b in at.button if "Infectar" in b.label)
    attack_button.click().run(timeout=90)
    assert not at.exception

    defend_button = next(b for b in at.button if "Defender" in b.label)
    defend_button.click().run(timeout=60)
    assert not at.exception

    eot_button = next(b for b in at.button if "ataque adaptativo" in b.label)
    eot_button.click().run(timeout=90)
    assert not at.exception
    assert (
        any("resiste incluso al ataque adaptativo" in s.value for s in at.success)
        or any("rompe la defensa" in e.value for e in at.error)
        or any("rompe el voto correcto" in w.value for w in at.warning)
    )


def test_block3_certify_radius_button_no_crash(isolated_seed_store):
    # Igual que el pipeline completo de arriba, pero pulsando además
    # "Calcular radio certificado" (procedimiento CERTIFY completo, no
    # solo el voto empírico de "Defender").
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=90)

    depth_slider = next(s for s in at.sidebar.slider if "Profundidad" in s.label)
    depth_slider.set_value(20).run(timeout=30)
    at.sidebar.button[0].click().run(timeout=60)
    assert not at.exception

    validate_seed_button = next(b for b in at.button if "Validar" in b.label)
    validate_seed_button.click().run(timeout=30)
    assert not at.exception

    attack_button = next(b for b in at.button if "Infectar" in b.label)
    attack_button.click().run(timeout=90)
    assert not at.exception

    defend_button = next(b for b in at.button if "Defender" in b.label)
    defend_button.click().run(timeout=90)
    assert not at.exception

    certify_radius_button = next(b for b in at.button if "Calcular radio certificado" in b.label)
    certify_radius_button.click().run(timeout=60)
    assert not at.exception
    assert any("calcula un número" in i.value for i in at.info)
    assert (
        any("Radio certificado:" in s.value for s in at.success)
        or any("ABSTAIN" in w.value for w in at.warning)
    )


# ---------------------------------------------------------------------
# Pestaña Demo (tres actos)
# ---------------------------------------------------------------------

def test_demo_tab_attack_and_rehearsal_defense(isolated_seed_store):
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=120)
    assert not at.exception

    at.button(key="demo_attack").click().run(timeout=90)
    assert not at.exception
    assert at.session_state["demo_attacked_pred"] == 7  # el ataque engaña al modelo

    # Modo ensayo (por defecto): azar clásico, no gasta ni registra nada.
    at.button(key="demo_defend").click().run(timeout=90)
    assert not at.exception
    assert at.session_state["demo_real"] is False
    assert not (isolated_seed_store / "inference_log.json").exists()
    assert any("Todavía no hay ninguna decisión real" in i.value for i in at.info)


def test_demo_tab_audits_real_decision_and_detects_insider(isolated_seed_store):
    # Copia aislada de la decisión real #1 (y de lo que necesita su auditoría).
    import shutil

    root = Path(APP_PATH).resolve().parent.parent / "seed_pool"
    shutil.copy(root / "inference_log.json", isolated_seed_store / "inference_log.json")
    shutil.copytree(root / "inference_models", isolated_seed_store / "models")
    shutil.copytree(root / "inference_inputs", isolated_seed_store / "inputs")
    shutil.copytree(root / "auditorias", isolated_seed_store / "audits")

    at = AppTest.from_file(APP_PATH)
    at.run(timeout=120)
    at.button(key="demo_attack").click().run(timeout=90)
    at.button(key="demo_defend").click().run(timeout=90)
    at.button(key="demo_audit_btn").click().run(timeout=180)
    assert not at.exception

    from seed_management.audit import audit_passed

    assert audit_passed(at.session_state["demo_audit"])

    at.button(key="demo_tamper_btn").click().run(timeout=180)
    assert not at.exception
    assert not audit_passed(at.session_state["demo_tamper"])
