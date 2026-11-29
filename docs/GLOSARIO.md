# Glosario

Términos y siglas que aparecen en el código y la documentación, en orden
alfabético. Entre paréntesis, dónde se usa o qué decisión lo introduce.

**Adversarial examples (ejemplos adversarios).** Entradas modificadas de
forma casi imperceptible para que un modelo de IA se equivoque. El ataque
de la demo es de este tipo (`dp_smoothing/attack.py`).

**AerSimulator.** Simulador de Qiskit, con o sin modelo de ruido. Todo el
código debe poder ejecutarse contra él sin tocar la cola real (D6).

**Alice y Bob.** Nombres ficticios de la presentación para las
identidades #34 y #36 del dataset AT&T/ORL (decisión #2).

**Auditoría de una decisión.** Comprobación de que una decisión
registrada de la defensa se puede recalcular desde fuera con la semilla
revelada (`seed_management/inference_audit.py`, D26).

**Auditoría de una semilla.** Comprobación de que una semilla salió del
circuito declarado, se selló antes de conocer drand y se combinó como se
dice (`seed_management/audit.py`, D23–D25).

**Box-Muller.** Transformación que convierte bytes uniformes del DRBG en
ruido gaussiano para el smoothing (`dp_smoothing/smoothing.py`).

**Commit-reveal (compromiso y revelado).** Se publica primero un hash
(compromiso) y el dato solo después (revelado). Aquí: el hash de los
counts se sella antes de usarse; la semilla se revela al consumirse.

**Compromiso (`commitment_sha256`).** SHA-256 del JSON canónico con los
counts, el `job_id` y una sal. Es lo que se sella en las TSA y en Rekor.

**Conectividad en rejilla.** Cada qubit conectado a sus 4 vecinos. Hace
falta para que un circuito RCS sea difícil de simular antes de que el
ruido borre la señal (`spoofing_cost/`, `docs/PITCH.md` → "Fundamentos").

**Counts.** Recuento de resultados medidos por el ordenador cuántico
(cadena de bits → veces observada).

**CSPRNG.** Generador pseudoaleatorio criptográficamente seguro.

**CURBy.** Baliza pública de aleatoriedad certificada por test de Bell de
NIST y la Universidad de Colorado Boulder (2025). Pública, no privada.

**D1…D26.** Decisiones de diseño numeradas en `docs/DECISIONS.md`.

**Decisión registrada.** Entrada de `seed_pool/inference_log.json` con
semilla, foto, modelo, hash del ruido y votos, publicada en Rekor (D26).

**DP-SGD.** Entrenamiento con privacidad diferencial. Diseñado, no
implementado (D3, D13).

**drand.** Baliza pública de aleatoriedad (League of Entropy) con una
ronda cada 30 s. La semilla usa la primera ronda posterior al último
sello (D19, D20, D24).

**DRBG / HMAC-DRBG.** Generador determinista de bits aleatorios del
estándar NIST SP 800-90A; expande la semilla corta en todo el ruido
necesario (`seed_management/drbg.py`, D5, D12).

**FIFO de semillas.** Las semillas se consumen en el orden en que se
generaron, para que nadie elija la que le conviene (D26).

**Heavy-hex.** Topología de los procesadores Heron de IBM: cada qubit
tiene 2 o 3 vecinos.

**Heron.** Familia de procesadores superconductores de IBM (156 qubits)
usada en el proyecto: `ibm_marrakesh`, `ibm_kingston`, `ibm_fez`.

**Insider.** Alguien con acceso al sistema que controla o conoce el
generador de azar. Es la amenaza que el proyecto hace detectable (D7).

**MPS.** *Matrix product state*, método de simulación clásica eficiente
para circuitos con poco entrelazamiento (usado en `spoofing_cost/`).

**Nighthawk.** Procesador de IBM de 120 qubits en rejilla cuadrada
(2025). No disponible en el plan abierto de la cuenta del proyecto.

**PGD.** *Projected gradient descent*, el ataque adversario dirigido de
la demo (ε = 0,02).

**Quantinuum / JPMorganChase.** Demostraron aleatoriedad certificada por
RCS con 56 qubits en 2025 (Nature 640). Es el régimen al que apunta el
proyecto.

**Randomized smoothing.** Defensa que clasifica muchas copias de la
entrada con ruido aleatorio y vota (Cohen et al., 2019).

**RCS.** *Random circuit sampling*: ejecutar un circuito cuántico
aleatorio y muestrear sus salidas. Es la fuente cuántica del proyecto
(`rcs_xeb/`, D4, D10).

**Rekor.** Registro de transparencia público y de solo añadir de
Sigstore. Cada compromiso y cada decisión se publican ahí, firmados con
la clave del proyecto (`seed_management/rekor_log.py`, D24, D26).

**Semilla.** 512 bits: SHA-512(counts ‖ ronda de drand ‖ hash de bloque
de Bitcoin) (D19, D20).

**Semilla pública del circuito.** El hash de un bloque de Bitcoin elige
el circuito RCS, para que nadie lo elija a conveniencia
(`rcs_xeb/public_seed.py`).

**Spoofing (falsificación del XEB).** Fabricar counts con buen XEB sin
ordenador cuántico, simulando el circuito. A 8 qubits tarda milisegundos
(`spoofing_cost/`).

**TSA (RFC 3161).** Autoridad de sellado de tiempo. Se usan dos, FreeTSA
y DigiCert, cada una verificada contra su raíz fijada
(`seed_management/timestamp_commit.py`, D23, D25).

**XEB.** *Cross-entropy benchmarking*: mide si las salidas favorecen las
cadenas que la teoría dice más probables para ese circuito. ≈ 0 con ruido
uniforme, > 0 si el circuito se ejecutó de verdad. Se aceptan semillas
con XEB en [0,5, 1,5] (`rcs_xeb/xeb.py`).
