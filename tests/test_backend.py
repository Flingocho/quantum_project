import pytest

from rcs_xeb.backend import pick_backend_by_layout_calibration
from rcs_xeb.circuits import generate_rcs_circuit


def _ibm_service_or_skip():
    # Sin cuenta guardada (o con un token caducado) este test no puede
    # correr: se salta en vez de fallar, para que un clon nuevo del repo
    # pase la batería completa sin credenciales de IBM.
    from qiskit_ibm_runtime import QiskitRuntimeService

    try:
        QiskitRuntimeService()
    except Exception as ex:  # noqa: BLE001
        pytest.skip(f"Sin credenciales válidas de IBM Quantum Platform: {ex}")


def test_pick_backend_by_layout_calibration_picks_among_candidates():
    # Requiere conexión a IBM Quantum Platform y credenciales ya
    # guardadas — mismo criterio que test_public_seed.py y
    # test_drand_beacon.py (test contra la API real, no mockeado).
    _ibm_service_or_skip()
    qc = generate_rcs_circuit(num_qubits=8, depth=16, seed=0)
    candidates = ["ibm_marrakesh", "ibm_kingston", "ibm_fez"]

    chosen, detail = pick_backend_by_layout_calibration(qc, candidates)

    assert chosen in candidates
    assert set(detail.keys()) == set(candidates)
    # Al menos el elegido tiene un error medio calculado y es el mínimo
    # de los que sí se pudieron calcular.
    valid = {k: v for k, v in detail.items() if v is not None}
    assert detail[chosen] == min(valid.values())
