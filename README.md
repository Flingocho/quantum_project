# Randomness auditable para IA robusta

Proyecto para el hackathon Quantum Madrid (BasQ x IBM Quantum, 27–29 nov
2026, presentado como reto propio). Genera aleatoriedad auditable con
**Random Circuit Sampling + XEB** en hardware superconductor de IBM, la
expande con un DRBG y la usa como fuente de ruido para **randomized
smoothing** sobre un modelo de reconocimiento facial.

La tesis, en una frase: la randomness auditable **no mejora numéricamente**
las garantías de smoothing frente a un buen CSPRNG; lo que aporta es
**auditabilidad** frente a un generador predecible o manipulado.

## Puesta en marcha

Requisitos: Python 3.12 y Linux/macOS.

```bash
git clone git@github.com:Flingocho/quantum_project.git
cd quantum_project
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` **no** instala el stack de ML (torch, torchvision,
facenet-pytorch): tienen un conflicto de versiones de numpy con Qiskit.
Sigue el procedimiento, en ese orden exacto, de
[`modules/dp_smoothing.md` → "Instalación de las dependencias de ML"](modules/dp_smoothing.md#instalación-de-las-dependencias-de-ml).

El dataset (Olivetti faces) y los pesos preentrenados (`vggface2`) se
descargan solos la primera vez.

### Lanzar la interfaz

```bash
streamlit run ui/app.py
```

Abre http://localhost:8501. La UI funciona entera con `AerSimulator`, sin
cuenta de IBM.

### Tests

```bash
python -m pytest -q
```

Tardan unos 4 minutos. Algunos tests llaman a APIs públicas reales
(Bitcoin, drand), así que necesitan conexión a internet. El test que
consulta IBM Quantum Platform se salta solo si no hay credenciales válidas.

## Cuenta de IBM Quantum (opcional)

Solo hace falta para ejecutar en hardware real o para usar un modelo de
ruido calibrado de un backend real. Crea una cuenta en
https://quantum.cloud.ibm.com, copia tu API token y el CRN de tu
instancia, y guárdalos **una vez** desde un intérprete local:

```python
from qiskit_ibm_runtime import QiskitRuntimeService
QiskitRuntimeService.save_account(
    channel="ibm_quantum_platform", token="<TOKEN>", instance="<CRN>",
    set_as_default=True,
)
```

Esto guarda las credenciales en `~/.qiskit/qiskit-ibm.json`. **Nunca
pongas el token en el código ni en el repo** (ver `AGENTS.md`). La cuota
gratuita es pequeña (10 min de ejecución) y la cola es compartida, así que
cualquier código nuevo debe poder probarse antes contra `AerSimulator`.

## Qué no está en el repo (a propósito)

| Qué | Dónde vive | Cómo se obtiene |
|---|---|---|
| Reserva cifrada de semillas validadas por XEB | `seed_management/.seed_store/` | Es local de cada máquina. Un clon nuevo empieza con la reserva vacía; se rellena desde la UI o con `seed_pool/generate_pool.py` (gasta cuota de IBM). |
| Clave de esa reserva | `seed_management/.seed_store_key` o la variable `SEED_STORE_KEY` | Se genera sola la primera vez. |
| Checkpoints del entrenamiento robusto (~1,2 GB) | `dp_smoothing/checkpoints/` | Se regeneran con `dp_smoothing/robust_training.py`. La demo en vivo no los usa. |

## Estructura

| Carpeta | Qué hay |
|---|---|
| `rcs_xeb/` | Bloque 1: circuitos RCS, cálculo de XEB, backends (simulador ↔ IBM real) y semilla pública del circuito. |
| `seed_management/` | Bloque 2: extracción de semilla, HMAC-DRBG, combinación con drand y reserva cifrada de consumo único. |
| `dp_smoothing/` | Bloque 3b: modelo facial, randomized smoothing, ataques PGD/EOT y entrenamiento robusto. |
| `ui/` | Interfaz Streamlit de la demo. |
| `hardware_comparison/` | Corridas reales archivadas: hardware IBM vs. simulador, de punta a punta. |
| `seed_pool/` | Generación de la reserva de semillas operativas para la demo. |
| `nist_sts_validation/` | Validación estadística NIST STS de la salida del DRBG. |
| `tests/` | Tests con pytest. |

## Documentación: en qué orden leerla

1. [`SYSTEM_OVERVIEW.md`](SYSTEM_OVERVIEW.md): narrativa, tesis y qué queda fuera de alcance.
2. [`ARCHITECTURE.md`](ARCHITECTURE.md): pipeline técnico de los tres bloques.
3. [`DECISIONS.md`](DECISIONS.md): alternativas descartadas y por qué. **Léelo antes de proponer un cambio de dirección.**
4. [`TASKS.md`](TASKS.md): backlog actual.
5. [`PROGRESS.md`](PROGRESS.md): log de sesiones (lo más reciente arriba) y guion del pitch.
6. [`modules/`](modules/): un documento por bloque, con lo que se implementó de verdad.
7. [`project.md`](project.md) y [`REVISION_EXTERNA.md`](REVISION_EXTERNA.md): descripción objetiva y revisiones externas.

Para colaborar, incluso si trabajas con un agente de IA, sigue las
convenciones de [`AGENTS.md`](AGENTS.md): qué actualizar al cerrar una
tarea y las reglas de seguridad no negociables. `CLAUDE.md` es el contexto
que lee Claude Code al entrar en el repo.
