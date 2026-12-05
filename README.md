<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="branding/quantum_trust_logo_fondo_oscuro.png">
  <img alt="Quantum Trust" src="branding/quantum_trust_logo_fondo_claro.png" width="520">
</picture>

**Azar cuántico auditable para randomized smoothing**

</div>

**Quantum Trust** genera azar en hardware cuántico de IBM (Random Circuit
Sampling + XEB), lo sella en registros públicos antes de usarlo y lo combina
con balizas públicas. Aquí se usa como fuente de ruido de una defensa de IA (*randomized
smoothing*) cuyas decisiones quedan registradas y se pueden recalcular
desde fuera.

Autor y mantenedor: **Jaime Vidal**. Origen: proyecto presentado en el
Qiskit Fall Fest 2026 (42 Madrid).

## Motivación técnica

*Randomized smoothing* clasifica muchas copias de la entrada con ruido
gaussiano y vota. Su garantía depende de que el ruido sea imprevisible:
quien controla el generador puede hacerlo predecible sin que se note, y un
generador clásico manipulado es indistinguible de uno honesto desde fuera.
Este proyecto hace **auditable** el origen y el uso de ese ruido.

El azar auditable **no mejora numéricamente** las garantías de la defensa
frente a un buen generador clásico; aporta **auditabilidad** frente a un
generador manipulado.

## Cómo funciona

```mermaid
flowchart LR
    A["Circuito RCS<br/>elegido por un bloque<br/>de Bitcoin"] --> B["Ejecución en<br/>IBM Heron<br/>+ XEB"]
    B --> C["Compromiso SHA-256<br/>sellado en 2 TSA<br/>y en Rekor"]
    C --> D["Ronda de drand<br/>posterior al sello"]
    D --> E["Semilla =<br/>SHA-512(counts ‖ drand ‖ Bitcoin)"]
    E --> F["HMAC-DRBG<br/>(NIST SP 800-90A)<br/>→ ruido del smoothing"]
    F --> G["Decisión registrada<br/>y publicada en Rekor"]
```

1. **Generación.** Un hash de bloque de Bitcoin elige un circuito RCS de 8
   qubits y profundidad 16, que se ejecuta en un procesador Heron r2 de IBM
   (2000 shots). El XEB contra la simulación ideal valida que los counts
   salieron del hardware (D4).
2. **Compromiso.** SHA-256 del JSON canónico con counts, `job_id` y una sal,
   sellado en dos autoridades de sellado de tiempo RFC 3161 (FreeTSA y
   DigiCert) y publicado en el Rekor de producción de Sigstore (D23, D24).
3. **Combinación.** Se espera a la primera ronda de drand posterior al
   sello; la semilla es SHA-512(counts ‖ drand ‖ hash de Bitcoin). Como el
   compromiso es anterior a la ronda, nadie pudo elegir la semilla final.
4. **Uso.** La semilla, secreta hasta su consumo y usada una sola vez en
   orden de generación, alimenta un HMAC-DRBG que produce el ruido gaussiano
   (Box-Muller) del smoothing.
5. **Registro.** Cada decisión guarda las huellas del modelo, la entrada, el
   ruido usado y los votos, y su hash se publica en Rekor al decidir (D26).
6. **Auditoría.** `seed_pool/verify_seed.py` y
   `seed_pool/verify_inference.py` recalculan todo desde fuera (9
   comprobaciones por decisión). Ejemplo comentado en
   [`seed_pool/ejemplo_auditoria.md`](seed_pool/ejemplo_auditoria.md).

## Resultados (datos reales)

- **30 semillas** generadas en hardware real (`ibm_marrakesh`,
  `ibm_kingston`, `ibm_fez`) con el protocolo completo. Las auditorías de
  las 12 ya consumidas están en `seed_pool/auditorias/`; el registro de
  todos los intentos, en `seed_pool/generation_log.json`. Copia pública de
  solo añadir, actualizada al terminar cada tanda:
  [auditable-randomness-log](https://github.com/Flingocho/auditable-randomness-log).
- **2 decisiones** de la defensa registradas en el Rekor de producción
  (índices 4164931776 y 4174860999), auditables desde fuera
  (`seed_pool/inference_log.json`).
- **Entropía:** ~5 bits de entropía mínima por medición a 8 qubits (NIST SP
  800-90B) (`seed_pool/entropia/`).
- **Error por puerta:** 0,64 % de error efectivo por puerta de dos qubits en
  `ibm_marrakesh` con circuitos nativos y XEB normalizado
  (`spoofing_cost/xeb_native/`).
- **Verificación:** un circuito de 49 qubits en rejilla se verifica en unas
  4–5 h en una GPU de portátil con redes tensoriales
  (`spoofing_cost/gpu_verification/`).

Verificador en el navegador sobre la decisión #2:
https://quantum.13-39-35-205.sslip.io/demo.html

## Límites

- Con 8 qubits el sistema es **auditable, no certificable**: los circuitos
  se pueden simular clásicamente en milisegundos. El umbral medido para que
  el XEB no se pueda falsificar está en unos 50–60 qubits con conectividad
  en rejilla (`spoofing_cost/`).
- La auditoría no detecta que quien custodia la reserva lea una semilla aún
  no usada; se mitiga separando funciones.
- La defensa con σ = 0,045 recupera la identidad correcta en una parte de
  los casos, no en todos (`demo_examples/`).

Más detalle: el flujo completo en [`docs/FLUJO.md`](docs/FLUJO.md), la
arquitectura en [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), las preguntas
técnicas en [`docs/FUNDAMENTOS.md`](docs/FUNDAMENTOS.md) y los términos en
[`docs/GLOSARIO.md`](docs/GLOSARIO.md).

## Puesta en marcha

Requisitos: Python 3.12, Linux o macOS.

```bash
git clone <url-del-repositorio>
cd quantum_project
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Dependencias de ML

`requirements.txt` **no** instala el stack de ML (torch, torchvision,
facenet-pytorch): `facenet-pytorch` declara un `numpy<2.0` anticuado que,
si pip lo respeta, rompe Qiskit (`ValueError: NoneType copy mode not
allowed`). En la práctica funciona con numpy 2.x. Con el venv activado, en
este orden exacto:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install scikit-learn facenet-pytorch   # esto degrada numpy a 1.x
pip install "numpy>=2.0"                    # lo vuelve a subir...
# ...pero deja torch con el ABI de numpy roto: reinstalar torch y
# torchvision limpios, en ese orden, con numpy>=2.0 ya instalado
pip install --force-reinstall --no-deps torch --index-url https://download.pytorch.org/whl/cpu
pip install --force-reinstall --no-deps torchvision --index-url https://download.pytorch.org/whl/cpu
```

Comprobación rápida:

```python
import numpy, qiskit, torch
from facenet_pytorch import InceptionResnetV1
torch.from_numpy(numpy.zeros(3, dtype=numpy.float32))  # no debe lanzar
InceptionResnetV1(pretrained='vggface2').eval()          # no debe lanzar
```

El dataset de caras (AT&T/ORL, vía scikit-learn) y los pesos
preentrenados (`vggface2`) se descargan solos la primera vez.

### Demo guiada

```bash
streamlit run ui/pitch_app.py
```

Recorrido por pasos del ataque, la defensa y la auditoría. El caso de identidades (Alice atacada para pasar por Bob) va precalculado
desde la decisión real #2; en directo solo se ejecutan la auditoría y la
simulación de un insider.

### La interfaz completa

```bash
streamlit run ui/app.py
```

Abre http://localhost:8501. Funciona entera con `AerSimulator`, sin
cuenta de IBM. Tiene una pestaña por bloque del pipeline y la demo en
tres actos con cálculo en vivo.

### Auditar una decisión o una semilla, desde fuera

```bash
python seed_pool/verify_inference.py --sequence 2   # una decisión de la defensa
python seed_pool/verify_seed.py seed_pool/auditorias/<seed_id>.json   # una semilla
```

Qué comprueba cada auditoría y cómo leer los JSON:
[`seed_pool/ejemplo_auditoria.md`](seed_pool/ejemplo_auditoria.md).

### Tests

```bash
python -m pytest -q
```

Algunos tests llaman a APIs públicas reales (Bitcoin, drand) y necesitan
internet. El que consulta IBM Quantum Platform se salta solo si no hay
credenciales.

## Cuenta de IBM Quantum (opcional)

Solo hace falta para ejecutar en hardware real o usar un modelo de ruido
calibrado. Crea una cuenta en https://quantum.cloud.ibm.com y guarda las
credenciales **una vez** desde un intérprete local:

```python
from qiskit_ibm_runtime import QiskitRuntimeService
QiskitRuntimeService.save_account(
    channel="ibm_quantum_platform", token="<TOKEN>", instance="<CRN>",
    set_as_default=True,
)
```

Se guardan en `~/.qiskit/qiskit-ibm.json`. **Nunca pongas el token en el
código ni en el repo**. La cuota gratuita
es pequeña y la cola es compartida: todo código nuevo debe poder probarse
contra `AerSimulator` (D6).

## Qué no está en el repo (a propósito)

| Qué | Dónde vive | Por qué no se versiona |
|---|---|---|
| Reserva cifrada de semillas sin consumir | `seed_management/.seed_store/` | Las semillas son secretas hasta que se usan (commit-reveal). Un clon nuevo empieza vacío. |
| Clave de esa reserva | `seed_management/.seed_store_key` o `SEED_STORE_KEY` | Descifraría las semillas no usadas. |
| Clave privada de firma en Rekor | `seed_management/.rekor_signing_key.pem` | Permitiría firmar entradas en nombre del proyecto. La pública (`rekor_public_key.pem`) sí está. |
| Reserva y registro del modo simulador | `seed_management/.seed_store_simulator/`, `seed_pool/generation_log_simulator.json` | Semillas de simulador, nunca mezcladas con las reales. |
| Checkpoints del entrenamiento robusto (~1,2 GB) | `dp_smoothing/checkpoints/` | Se regeneran con `dp_smoothing/robust_training.py`. |

## Estructura del repositorio

| Carpeta | Qué hay | Documento |
|---|---|---|
| `rcs_xeb/` | Bloque 1: circuitos RCS, XEB, backends (simulador ↔ IBM) y semilla pública del circuito. | — |
| `seed_management/` | Bloque 2: extracción y combinación de la semilla, HMAC-DRBG, reserva cifrada, sellado (TSA, Rekor), registro de decisiones y auditoría. | [`seed_pool/ejemplo_auditoria.md`](seed_pool/ejemplo_auditoria.md) |
| `dp_smoothing/` | Bloque 3b: modelo facial, randomized smoothing, ataques PGD/EOT, entrenamiento robusto. | — |
| `seed_pool/` | Generación del lote real, registro de generación, decisiones registradas, auditorías publicadas y scripts de verificación. | [`seed_pool/README.md`](seed_pool/README.md) |
| `ui/` | `pitch_app.py` (demo guiada), `app.py` (interfaz completa), `demo_tab.py`, imágenes con atribuciones. | [`ui/assets/ATTRIBUTIONS.md`](ui/assets/ATTRIBUTIONS.md) |
| `pitch_demo/` | Precálculo del caso de la presentación desde una decisión real. | [`pitch_demo/README.md`](pitch_demo/README.md) |
| `web/` | Verificador en el navegador (auditoría de una decisión real contra Rekor, drand y Bitcoin). | [`web/README.md`](web/README.md) |
| `spoofing_cost/` | Coste de falsificar el XEB según qubits y conectividad; verificación en GPU (`gpu_verification/`) y error por puerta en circuitos nativos (`xeb_native/`). | [`spoofing_cost/README.md`](spoofing_cost/README.md) |
| `demo_examples/` | Ejemplos de ataque y defensa con semillas reales y por qué la defensa a veces falla. | [`demo_examples/README.md`](demo_examples/README.md) |
| `hardware_comparison/` | Corridas archivadas: hardware IBM frente a simulador. | [`hardware_comparison/README.md`](hardware_comparison/README.md) |
| `nist_sts_validation/` | Validación estadística NIST STS de la salida del DRBG. | [`nist_sts_validation/README.md`](nist_sts_validation/README.md) |
| `tests/` | Tests con pytest. | — |
| `docs/` | Arquitectura, flujo de punta a punta, preguntas técnicas y glosario. | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |

## Uso de herramientas de IA y código de terceros

- **IA:** desarrollado con ayuda de Claude Code (Anthropic) para el código
  y la documentación; todas las decisiones y resultados revisados por el
  equipo.
- **Librerías y servicios de terceros:** Qiskit, Qiskit Aer y Qiskit IBM
  Runtime (circuitos y acceso a IBM Quantum); PyTorch y facenet-pytorch
  (modelo FaceNet preentrenado en VGGFace2); scikit-learn (dataset AT&T/ORL
  Faces); Streamlit y Plotly (interfaz); cryptography (cifrado y firmas).
  Servicios públicos: IBM Quantum Platform, Sigstore Rekor, FreeTSA,
  DigiCert TSA, drand (League of Entropy) y la API de Blockstream para
  Bitcoin.
- **Imágenes de terceros** en `ui/assets/` (figuras de los papers de
  Goodfellow et al., Eykholt et al. y Sharif et al., y fotos con licencia
  libre): procedencia y licencia de cada una en `ui/assets/ATTRIBUTIONS.md`.
- **Ataques y defensa** implementados siguiendo la literatura citada:
  PGD (Madry et al., 2018), EOT (Athalye et al., 2018) y randomized
  smoothing (Cohen et al., 2019).

## Licencia

Código y documentación bajo licencia [MIT](LICENSE). Las imágenes de
terceros de `ui/assets/` quedan fuera y conservan su licencia original.

