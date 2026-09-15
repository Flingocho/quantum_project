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

from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parent.parent / "ui" / "app.py")


def test_generate_and_run_circuit_no_crash():
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception

    at.sidebar.button[0].click().run(timeout=120)
    assert not at.exception
    # histograma de bitstrings + heatmap qubit-por-qubit del más frecuente.
    assert len(at.get("plotly_chart")) == 2
    # 2 de la esfera de Bloch (siempre visible) + 3 del circuito (qubits,
    # capas, puertas) + 1 del XEB score.
    assert len(at.get("metric")) == 6
    # esfera de Bloch + diagrama del circuito generado.
    assert len(at.image) == 2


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
    # histograma + heatmap qubit-por-qubit + línea del barrido de profundidad.
    assert len(at.get("plotly_chart")) == 3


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

    assert len(at.image) == 2


def test_bloch_sphere_no_crash():
    # No depende de haber generado un circuito del Bloque 1 primero: la
    # sección de Bloch debe mostrar la esfera (estado |0⟩) desde la carga
    # inicial de la página, sin necesidad de aplicar ninguna rotación.
    at = AppTest.from_file(APP_PATH)
    at.run(timeout=60)
    assert not at.exception
    assert len(at.image) == 1
    assert [m.value for m in at.metric] == ["1.000", "0.000"]

    apply_button = next(b for b in at.button if "Aplicar" in b.label)
    apply_button.click().run(timeout=60)
    assert not at.exception
    assert len(at.image) == 1
    assert [m.value for m in at.metric] == ["0.500", "0.500"]

    # encadenar una segunda rotación no debe romper nada
    apply_button = next(b for b in at.button if "Aplicar" in b.label)
    apply_button.click().run(timeout=60)
    assert not at.exception

    reset_button = next(b for b in at.button if "Reiniciar" in b.label)
    reset_button.click().run(timeout=30)
    assert not at.exception
    assert len(at.image) == 1
    assert [m.value for m in at.metric] == ["1.000", "0.000"]
