"""Prueba de humo de la interfaz Streamlit.

Cubre específicamente la regresión documentada en modules/rcs_xeb.md: el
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
    return tmp_path


def test_generate_and_run_circuit_no_crash():
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception

    at.sidebar.button[0].click().run(timeout=120)
    assert not at.exception
    assert len(at.get("plotly_chart")) == 1  # histograma de bitstrings.
    # esfera de Bloch + diagrama del circuito generado + grid del dataset
    # + foto seleccionada por defecto en el Bloque 3.
    assert len(at.image) == 4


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

    # esfera de Bloch + diagrama del circuito + grid del dataset + foto
    # seleccionada por defecto en el Bloque 3.
    assert len(at.image) == 4


def _bloch_metrics(at) -> dict:
    return {m.label: m.value for m in at.metric if "medir" in m.label}


def test_bloch_sphere_no_crash():
    # No depende de haber generado un circuito del Bloque 1 primero: la
    # sección de Bloch debe mostrar la esfera (estado |0⟩) desde la carga
    # inicial de la página, sin necesidad de aplicar ninguna rotación.
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception
    # esfera de Bloch + grid del dataset + foto seleccionada (Bloque 3,
    # ambas siempre visibles).
    assert len(at.image) == 3
    assert _bloch_metrics(at) == {"P(medir 0)": "1.000", "P(medir 1)": "0.000"}

    apply_button = next(b for b in at.button if "Aplicar" in b.label)
    apply_button.click().run(timeout=60)
    assert not at.exception
    assert len(at.image) == 3
    assert _bloch_metrics(at) == {"P(medir 0)": "0.500", "P(medir 1)": "0.500"}

    # encadenar una segunda rotación no debe romper nada
    apply_button = next(b for b in at.button if "Aplicar" in b.label)
    apply_button.click().run(timeout=60)
    assert not at.exception

    reset_button = next(b for b in at.button if "Reiniciar" in b.label)
    reset_button.click().run(timeout=30)
    assert not at.exception
    assert len(at.image) == 3
    assert _bloch_metrics(at) == {"P(medir 0)": "1.000", "P(medir 1)": "0.000"}


def test_block2_certify_and_consume_seed_no_crash(isolated_seed_store):
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)

    # depth=20 para que el XEB del circuito ideal converja cerca de 1.0
    # y quede dentro del rango certificable [0.5, 1.5] de forma fiable.
    depth_slider = next(s for s in at.sidebar.slider if "Profundidad" in s.label)
    depth_slider.set_value(20).run(timeout=30)
    at.sidebar.button[0].click().run(timeout=60)
    assert not at.exception

    certify_button = next(b for b in at.button if "Certificar" in b.label)
    assert not certify_button.disabled, "XEB score debería estar dentro de rango con depth=20"
    certify_button.click().run(timeout=30)
    assert not at.exception
    assert any("certificada y guardada" in s.value for s in at.success)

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
    from seed_management.extraction import extract_certified_seed
    from seed_management.store import SeedStore

    seed = extract_certified_seed(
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
    from seed_management.extraction import extract_certified_seed
    from seed_management.store import SeedStore

    seed = extract_certified_seed(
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


def test_block3_full_pipeline_certify_attack_defend_no_crash(isolated_seed_store):
    # El flujo completo que cierra el círculo del proyecto: certificar
    # una semilla real (Bloque 2), atacar una foto (Bloque 3 paso 2), y
    # defenderla con randomized smoothing consumiendo esa semilla
    # (Bloque 3 paso 3).
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=90)

    depth_slider = next(s for s in at.sidebar.slider if "Profundidad" in s.label)
    depth_slider.set_value(20).run(timeout=30)
    at.sidebar.button[0].click().run(timeout=60)
    assert not at.exception

    certify_button = next(b for b in at.button if "Certificar" in b.label)
    assert not certify_button.disabled
    certify_button.click().run(timeout=30)
    assert not at.exception
    assert any("certificada y guardada" in s.value for s in at.success)

    attack_button = next(b for b in at.button if "Infectar" in b.label)
    attack_button.click().run(timeout=90)
    assert not at.exception

    defend_button = next(b for b in at.button if "Defender" in b.label)
    assert not defend_button.disabled, "debería haber una semilla certificada disponible"
    defend_button.click().run(timeout=90)
    assert not at.exception
    assert any("Semilla certificada usada" in i.value for i in at.info)
    # tres desenlaces posibles del voto de smoothing, cada uno en su
    # propio tipo de mensaje — basta con que aparezca alguno.
    assert (
        any("Defensa exitosa" in s.value for s in at.success)
        or any("El ataque sigue funcionando" in e.value for e in at.error)
        or any("tampoco es la" in w.value for w in at.warning)
    )
