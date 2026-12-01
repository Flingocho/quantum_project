<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="branding/quantum_trust_logo_fondo_oscuro.png">
  <img alt="Quantum Trust" src="branding/quantum_trust_logo_fondo_claro.png" width="560">
</picture>

### Azar que se puede demostrar.

Generamos azar en ordenadores cuánticos de IBM, lo sellamos en público antes de usarlo<br>
y hacemos que cualquiera pueda comprobar cada uso. **¿De quién te fías? Con Quantum Trust, no hace falta fiarse.**

[![Demo en vivo](https://img.shields.io/badge/demo-en%20vivo-22d3ee?style=for-the-badge)](https://quantum.13-39-35-205.sslip.io/demo.html)
[![Tragaperras verificable](https://img.shields.io/badge/tragaperras-verificable-8b7cf6?style=for-the-badge)](https://quantum.13-39-35-205.sslip.io/casino.html)
[![Para inversores](https://img.shields.io/badge/resumen-para%20evaluadores-34d399?style=for-the-badge)](docs/QUANTUM_TRUST.md)

![IBM Quantum](https://img.shields.io/badge/IBM%20Quantum-Heron%20r2-0f62fe?logo=ibm&logoColor=white)
![Qiskit](https://img.shields.io/badge/Qiskit-6929C4?logo=qiskit&logoColor=white)
![Sigstore Rekor](https://img.shields.io/badge/Sigstore-Rekor-2e2f5b)
![drand](https://img.shields.io/badge/drand-League%20of%20Entropy-555)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab?logo=python&logoColor=white)
[![Licencia MIT](https://img.shields.io/badge/licencia-MIT-green)](LICENSE)

[Web](https://quantum.13-39-35-205.sslip.io/) · [Resumen](docs/QUANTUM_TRUST.md) · [Estado y cifras](docs/ESTADO.md) · [Documentación](docs/README.md) · [Puesta en marcha](#puesta-en-marcha)

</div>

---

## El problema

Sorteos públicos, juegos y defensas de IA dependen del azar, y **hoy hay que
creérselo**. Un generador clásico amañado y uno honesto son indistinguibles
desde fuera. Ya ha pasado: el director de seguridad de varias loterías de
EE. UU. amañó el generador durante años sin que nadie lo notara.

El caso más exigente es la IA. Un ruido invisible basta para engañar a un
reconocimiento facial, y las mejores defensas (*randomized smoothing*)
funcionan con ruido aleatorio: **quien controla ese ruido controla la
defensa.**

<div align="center">

| Alice | + ruido invisible | = foto atacada | la IA ve a… |
|:---:|:---:|:---:|:---:|
| <img src="web/assets/original.png" width="130" alt="Alice"> | <img src="web/assets/diff.png" width="130" alt="Ruido adversario"> | <img src="web/assets/attacked.png" width="130" alt="Foto atacada"> | <img src="web/assets/target.png" width="130" alt="Bob"> |
| identidad #34 | ningún píxel cambia más de un 2 % | parece la misma foto | **Bob, al 98,4 %** |

Con la defensa alimentada por azar cuántico de IBM: **200 de 200 copias votan por Alice.**<br>
<sub>Decisión real #2, registrada en el Rekor de producción de Sigstore (índice 4174860999). <a href="https://quantum.13-39-35-205.sslip.io/demo.html">Audítala en tu navegador</a>.</sub>

</div>

## La solución

```mermaid
flowchart LR
    A["⚛️ Generar<br/>circuito aleatorio<br/>en IBM Heron"] --> B["🔒 Sellar<br/>2 autoridades de sellado<br/>+ Rekor (Sigstore)"]
    B --> C["🎲 Mezclar<br/>con drand y Bitcoin,<br/>posteriores al sello"]
    C --> D["⚙️ Usar<br/>HMAC-DRBG (NIST)<br/>sorteo · partida · defensa IA"]
    D --> E["✅ Auditar<br/>cualquiera recalcula<br/>cada uso"]
```

El orden es la clave: el resultado cuántico queda **sellado en público antes
de que exista** la baliza con la que se mezcla, así que nadie, ni nosotros,
puede elegir el resultado final. Y cada uso queda registrado: si alguien de
dentro cambia algo, aunque rehaga las huellas, **se detecta**.

## Qué funciona hoy

<div align="center">

| **+28.000** | **30** | **2** | **9** | **0,64 %** |
|:---:|:---:|:---:|:---:|:---:|
| mediciones en hardware<br>cuántico real de IBM | semillas con el protocolo<br>completo en Rekor | decisiones de IA<br>auditables por cualquiera | comprobaciones<br>independientes por decisión | error por puerta medido<br>en IBM Heron |

</div>

- **Compruébalo sin instalar nada:** la [demo](https://quantum.13-39-35-205.sslip.io/demo.html) audita una
  decisión real contra Rekor, drand y Bitcoin desde tu navegador, y simula
  un insider que intenta hacer trampa.
- **Juego regulado:** en la [tragaperras verificable](https://quantum.13-39-35-205.sslip.io/casino.html), cada
  tirada tiene su botón *Verificar tirada*. Hoy el jugador tiene que creerse
  el certificado; así lo comprueba él mismo.
- **Todo es público y recalculable:** las auditorías de las 12 semillas ya
  consumidas están en `seed_pool/auditorias/` y las decisiones en
  `seed_pool/inference_log.json`.
- **Medido en un portátil:** un circuito de 49 qubits se verifica en unas
  4–5 h con una GPU de consumo (`spoofing_cost/gpu_verification/`).

> [!NOTE]
> **Hoy es auditable, no certificable.** Con 8 qubits, un ordenador clásico
> puede imitar los circuitos (`spoofing_cost/`); la garantía actual viene del
> sellado previo, la mezcla con balizas públicas y el registro. El umbral
> para que no se pueda falsificar está en unos 50–60 qubits en rejilla, y ese
> hardware (IBM Nighthawk) ya se contrata por minuto. El azar auditable no
> mejora numéricamente la defensa frente a un buen generador clásico: aporta
> que se pueda **comprobar** que nadie lo manipuló.

## Hoja de ruta

| | Nivel | Qué |
|:---:|---|---|
| ✅ | **Auditable** | Cadena completa sobre IBM Heron: sellado previo, mezcla con balizas y auditoría por cualquiera |
| 🔜 | **Inimitable** | Semillas en IBM Nighthawk (~50 qubits en rejilla) que ningún ordenador clásico imita a tiempo |
| 2027 | **Certificado** | Verificación periódica de una muestra de semillas con supercomputación |
| 2027–28 | **Garantizado** | Verificación de cada lote, con más fidelidad del hardware |

Más detalle, mercado y modelo: [`docs/QUANTUM_TRUST.md`](docs/QUANTUM_TRUST.md).

## Equipo

**Jaime Vidal · Ines Sainz · Pablo Benitez · Alvaro Cristobal · Eduardo
Blazquez · Alberto Monteagudo · Fernando Jose Fernandez**

Nacimos como **Los Superpuestos** en el **Qiskit Fall Fest 2026 (42
Madrid)**, donde presentamos el proyecto el 29 de noviembre de 2026
(diapositivas: `slides.pdf`, exportadas de `ui/pitch_app.py`).

> [!TIP]
> **¿Eres una IA o llegas nuevo?** Empieza por [`docs/README.md`](docs/README.md):
> un índice de preguntas frecuentes con el documento exacto que las responde.
> El estado actual, con cifras, está en [`docs/ESTADO.md`](docs/ESTADO.md) y
> los términos en [`docs/GLOSARIO.md`](docs/GLOSARIO.md).

---

## Puesta en marcha

Requisitos: Python 3.12, Linux o macOS.

```bash
git clone <url-del-repositorio>
cd quantum_project
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` **no** instala el stack de ML (torch, torchvision,
facenet-pytorch), porque tiene un conflicto de versiones de numpy con
Qiskit. Sigue, en ese orden exacto, el procedimiento de
[`docs/modules/dp_smoothing.md` → "Instalación de las dependencias de ML"](docs/modules/dp_smoothing.md#instalación-de-las-dependencias-de-ml).

El dataset de caras (AT&T/ORL, vía scikit-learn) y los pesos
preentrenados (`vggface2`) se descargan solos la primera vez.

### La presentación (pitch + demo)

```bash
streamlit run ui/pitch_app.py
```

Quince diapositivas que siguen el guion de [`docs/PITCH.md`](docs/PITCH.md).
El caso de identidades (Alice atacada para pasar por Bob) va precalculado
desde la decisión real #2; en directo solo se ejecutan la auditoría y la
simulación de un insider. Se maneja con las flechas o un mando de
presentaciones. Detalle en [`docs/modules/presentacion.md`](docs/modules/presentacion.md).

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
[`docs/modules/auditoria.md`](docs/modules/auditoria.md) y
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
código ni en el repo** (ver [`AGENTS.md`](AGENTS.md)). La cuota gratuita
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
| `rcs_xeb/` | Bloque 1: circuitos RCS, XEB, backends (simulador ↔ IBM) y semilla pública del circuito. | [`docs/modules/rcs_xeb.md`](docs/modules/rcs_xeb.md) |
| `seed_management/` | Bloque 2: extracción y combinación de la semilla, HMAC-DRBG, reserva cifrada, sellado (TSA, Rekor), registro de decisiones y auditoría. | [`docs/modules/drbg_seeds.md`](docs/modules/drbg_seeds.md), [`docs/modules/auditoria.md`](docs/modules/auditoria.md) |
| `dp_smoothing/` | Bloque 3b: modelo facial, randomized smoothing, ataques PGD/EOT, entrenamiento robusto. | [`docs/modules/dp_smoothing.md`](docs/modules/dp_smoothing.md) |
| `seed_pool/` | Generación del lote real, registro de generación, decisiones registradas, auditorías publicadas y scripts de verificación. | [`seed_pool/README.md`](seed_pool/README.md) |
| `ui/` | `pitch_app.py` (presentación), `app.py` (interfaz completa), `demo_tab.py`, imágenes con atribuciones. | [`docs/modules/presentacion.md`](docs/modules/presentacion.md) |
| `pitch_demo/` | Precálculo del caso de la presentación desde una decisión real. | [`pitch_demo/README.md`](pitch_demo/README.md) |
| `web/` | Web pública con la demo interactiva (auditoría en el navegador). | [`web/README.md`](web/README.md) |
| `spoofing_cost/` | Curva de coste de falsificar el XEB según qubits y conectividad. | [`spoofing_cost/README.md`](spoofing_cost/README.md) |
| `demo_examples/` | Ejemplos de ataque y defensa con semillas reales y por qué la defensa a veces falla. | [`demo_examples/README.md`](demo_examples/README.md) |
| `hardware_comparison/` | Corridas archivadas: hardware IBM frente a simulador. | [`hardware_comparison/README.md`](hardware_comparison/README.md) |
| `nist_sts_validation/` | Validación estadística NIST STS de la salida del DRBG. | [`nist_sts_validation/README.md`](nist_sts_validation/README.md) |
| `tests/` | Tests con pytest. | — |
| `docs/` | Toda la documentación: visión, arquitectura, decisiones, pitch, estado, historial. | [`docs/README.md`](docs/README.md) |

Para colaborar, también con un agente de IA, sigue
[`AGENTS.md`](AGENTS.md). [`CLAUDE.md`](CLAUDE.md) es el contexto que lee
Claude Code al entrar en el repo.

## Uso de herramientas de IA y código de terceros

Como piden las bases del hackathon:

- **IA:** desarrollado con ayuda de Claude Code (Anthropic) para el código
  y la documentación; todas las decisiones y resultados revisados por el
  equipo.
- **Trabajo previo:** el proyecto se desarrolló durante las semanas
  anteriores al evento; el historial está en `docs/historial/PROGRESS.md`.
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

