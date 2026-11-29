# Comparativa documentada: semilla en hardware real de IBM vs. Qiskit

Esta carpeta documenta **dos ejecuciones reales**, cada una con **el
mismo circuito exacto** corrido en dos backends distintos — hardware
cuántico real de IBM y `AerSimulator` (Qiskit, ideal, sin ruido) —
llevadas de punta a punta por todo el pipeline del proyecto: circuito →
XEB → semilla validada por XEB → DRBG → ataque adversario → defensa por
randomized smoothing.

No es una demo en vivo dentro de la app — es un experimento aparte,
igual que `nist_sts_validation/`, pensado para dejar un resultado
íntegro y verificable archivado, no para recalcularse cada vez que se
abre la interfaz.

## Por qué la comparación es "fiel"

En cada corrida se genera **una única** semilla pública del circuito
(hash del último bloque de Bitcoin minado, ver `rcs_xeb/public_seed.py`)
y se construye **el mismo circuito estructural** — idénticos qubits,
profundidad y esa misma semilla — para las dos ramas de esa corrida. La
única variable que cambia entre una rama y otra, dentro de la misma
corrida, es el backend de ejecución. Cualquier diferencia en XEB, en la
semilla validada por XEB resultante, o en el comportamiento de la defensa
viene de esa única variable, no de que los circuitos fueran distintos
entre sí.

## Dos corridas, dos puntos de la curva profundidad↔ruido real

| | `output_08q_depth16/` | `output_12q_depth20/` |
|---|---|---|
| Qubits / profundidad | 8 / 16 | 12 / 20 |
| Shots | 2000 | 2000 |
| **XEB hardware real** (`ibm_marrakesh`) | **0.928** | **0.574** |
| XEB simulador ideal (mismo circuito) | 1.287 | 1.217 |
| Tiempo real consumido | 13.5s | 14.2s |
| Bloque de Bitcoin | #968983 | #968985 |

**Hallazgo propio, con datos reales, no solo teoría**: al subir de
8/16 a 12/20, el XEB en hardware real bajó de 0.928 a **0.574** — muy
cerca ya del límite inferior aceptable (0.5). Es exactamente el
trade-off que cabía esperar (más qubits y más profundidad acumulan más
error real del dispositivo — decoherencia, error de puerta, lecturas
erróneas), y confirma que "más profundidad" **no** mejora el resultado
en hardware real de la misma forma que ayuda a que el XEB *ideal*
converja a 1 (ver la tabla de simulador ideal ya documentada más abajo
en `docs/modules/rcs_xeb.md`). Con solo dos puntos no se puede trazar una
curva fiable de degradación de `ibm_marrakesh`, pero sí queda claro que
subir más los parámetros sin más pruebas intermedias arriesgaría salir
del rango válido `[0.5, 1.5]` directamente.

Los dos valores de simulador ideal (1.287 y 1.217) son coherentes entre
sí y con la tabla ya documentada en `docs/modules/rcs_xeb.md` (ambos por
encima de 1, esperable a estas profundidades antes de la convergencia
completa) — no hay que leerlos como "mejor/peor" que el hardware real,
son regímenes distintos (ideal sin ruido vs. ejecución física).

## La cadena completa (idéntica en las dos corridas, solo cambian los parámetros)

1. **Semilla pública del circuito**: hash del bloque de Bitcoin de turno
   (#968983 en la primera corrida, #968985 en la segunda — cada corrida
   usa el bloque más reciente en el momento de lanzarla, por diseño, no
   reproduce bit a bit la anterior). Decide qué circuito se genera — no
   es la semilla validada por XEB final de ninguna rama, ver D11 en
   `docs/DECISIONS.md`.

2. **Circuito RCS**, guardado en `output_<params>/circuit_quantum.qasm`
   y `circuit_qiskit.qasm` (idénticos byte a byte dentro de cada
   corrida — el mismo circuito en las dos ramas, con diagramas en
   `.png`).

3. **Validación de ambas semillas** (SHA-512 sobre los bitstrings
   observados, `seed_management/extraction.py`) — no se publican los
   512 bits en claro, solo su sha256 como huella de verificación, mismo
   criterio que `nist_sts_validation/`.

4. **Modelo**: el mismo `FaceIdentityClassifier` y procedimiento de
   entrenamiento que usa `ui/app.py` (200 épocas, embeddings
   precalculados). Precisión en test limpio: 100% en las dos corridas.

5. **Ataque PGD dirigido** (`dp_smoothing/attack.py`), una sola vez por
   corrida —no depende de la semilla de defensa—: identidad **#0** (foto
   índice 1) perturbada para que el modelo la clasifique como identidad
   **#5**, ε=0.02. Resultado prácticamente idéntico en las dos corridas
   (el ataque no depende del circuito cuántico): clasificada como **#5**
   con **99.7% de confianza**, distancia L2 real ≈ **0.94-0.95**.

6. **Defensa**, con la misma imagen atacada de cada corrida, una vez por
   semilla (σ=0.045, valor por defecto ya documentado en
   `docs/modules/dp_smoothing.md`):

   | | Voto mayoritario (300 muestras) | CERTIFY (n₀=100/n=1000/α=0.001) |
   |---|---|---|
   | **8q/16** — semilla quantum | clase **#0** (correcta) — 112/300 | ABSTAIN — pA̅=0.310 |
   | **8q/16** — semilla qiskit | clase **#4** (incorrecta) — 104/300 | ABSTAIN — pA̅=0.299 |
   | **12q/20** — semilla quantum | clase **#0** (correcta) — 131/300 | ABSTAIN — pA̅=0.331 |
   | **12q/20** — semilla qiskit | clase **#0** (correcta) — 112/300 | ABSTAIN — pA̅=0.368 |

   Nota de precisión: el paso de CERTIFY usa su propia tanda de ruido
   independiente del voto de arriba (nunca reutiliza las mismas muestras
   para elegir la clase y para certificarla — ver el docstring de
   `certify_radius`), así que su clase elegida en la fase `n0` es un dato
   distinto del ganador del voto de 300 muestras, no una confirmación de
   él.

## Interpretación honesta — lo que estos números NO demuestran

En la primera corrida, la semilla cuántica defendió bien y la del
simulador no; en la segunda, las dos defendieron bien. **Esto no
demuestra que la aleatoriedad cuántica sea mejor defendiendo — ni
siquiera de forma inconsistente.** Es exactamente la ilustración
empírica de D7 (`docs/DECISIONS.md`) y de "Alcance real de la
contribución" en `docs/project.md`:

- **Ninguna de las cuatro ramas obtuvo nunca un certificado formal** —
  las cuatro caen en ABSTAIN, con una cota inferior de confianza entre
  0.30 y 0.37, por debajo del 0.5 necesario. No hay garantía matemática
  en ningún caso, solo votos empíricos, algunos reñidos.
- Los votos ganadores rondan el 35-44% de los 300 — indicativo de que
  esta imagen atacada concreta, con σ=0.045, está cerca de una frontera
  de decisión, donde la realización concreta del ruido (de cualquier
  origen) puede inclinar el resultado.
- La semilla cuántica y la semilla del simulador son, para todos los
  efectos matemáticos de randomized smoothing, dos realizaciones
  igualmente válidas de ruido gaussiano — ninguna es "más aleatoria" o
  "más segura" en el sentido que le importa a la certificación de Cohen
  et al. Que en una corrida ganara una y en la otra empataran ambas es
  la varianza esperable entre realizaciones independientes, no una
  tendencia.
- Lo único que distingue de verdad a las semillas cuánticas de las de
  simulador no es ningún resultado de arriba — es que las de
  `ibm_marrakesh` tienen detrás un experimento físico verificable por un
  tercero (D7), cosa que las del simulador, por construcción, nunca
  podrán tener.

## Barrido de 20 pares de ataque (confirmación estadística, no un solo caso)

Un solo par de fotos es una anécdota, no una comparación — no permite
distinguir si una discrepancia entre semillas es un patrón real o el
efecto de que esa foto concreta esté cerca de una frontera de decisión.
`photo_pair_sweep.py` reconstruye las 4 semillas validadas por XEB de las dos
corridas de arriba (deterministamente, a partir de los `counts` ya
guardados — **sin volver a tocar hardware real**, coste de cuota = 0) y
mide el voto empírico sobre 20 pares de ataque aleatorios distintos
(ε=0.02, semilla RNG=42, reproducible).

| Semilla | Éxito sobre 20 pares |
|---|---|
| quantum (8q/16) | **15/20 (75.0%)** |
| qiskit (8q/16) | **15/20 (75.0%)** |
| quantum (12q/20) | **14/20 (70.0%)** |
| qiskit (12q/20) | **14/20 (70.0%)** |

**Resultado central**: dentro de cada corrida, la semilla quantum y la
semilla qiskit coincidieron en el resultado en **los 20 pares, sin
excepción**. La única discrepancia de todo el barrido fue entre las dos
corridas (8q/16 vs. 12q/20) en un único par de los 20 (par #0, foto
id#3→obj#26) — y ni siquiera ahí discreparon quantum y qiskit entre sí
dentro de la misma corrida, discreparon las 2 semillas de una corrida
frente a las 2 semillas de la otra. Sobre esta muestra, el origen del
ruido (cuántico validado por XEB vs. simulador) **no cambió el resultado ni
una sola vez** — la discrepancia observada en la primera prueba de un
solo par (ver más arriba: quantum ganó, qiskit no) era exactamente lo
que parecía: una anécdota de una imagen puntual cerca de una frontera de
decisión bajo σ=0.045, no un patrón que se repita con más datos. Es la
confirmación más sólida que tiene el proyecto de D7 hasta ahora: no
"a veces importa, a veces no", sino "con datos suficientes, no importa".

**Primer certificado formal real del proyecto**: sobre los 3 primeros
pares se corrió además `CERTIFY` completo (las 12 combinaciones,
~24s cada una). El par #1 (id#17 foto4 → obj#34) certificó de verdad en
las 4 semillas — radios entre 0.011 y 0.016 (norma L2), pequeños y sin
cubrir el ataque de esa imagen (L2=1.035), pero es la primera vez en
todo el proyecto que `certify_radius` no cae en ABSTAIN con datos
provenientes de hardware real. Los pares #0 y #2 sí abstuvieron en las
4 semillas (pA̅ entre 0.38 y 0.46).

Detalle completo (los 20 pares, las 4 semillas, y las 12 certificaciones
formales) en `photo_pair_sweep_results.json`. Tiempo total de la
corrida: 859s (~14.3 min) de cómputo local, 0s de cuota real.

## Coste real acumulado

**Corrección**: 13.5s y 14.2s eran tiempo transcurrido (incluye cola),
no tiempo de ejecución facturado — ver "Cuota real — corregida" en
`../seed_pool/README.md` para el motivo completo (se detectó ahí, con
un caso extremo de 2074.6s de reloj que facturó 3s reales). Estas dos
corridas concretas no tienen `job_id` registrado (son anteriores a esa
captura), así que su coste exacto no se puede verificar — por el mismo
orden de magnitud que el resto de trabajos medidos con precisión (~3s
cada uno), lo real ronda los 5-8s, no 27.7s. Margen de sobra en
cualquier caso si se quiere repetir con otros parámetros, pero el
hallazgo de la caída de XEB (0.928 → 0.574) es motivo para
subir con cautela y en pasos pequeños, no de golpe, si se decide seguir
explorando el límite superior.

## Ficheros de esta carpeta

- `README.md` — este documento.
- `run_comparison.py` — script que ejecuta el experimento completo de
  punta a punta. `NUM_QUBITS`/`DEPTH`/`SHOTS`/`REAL_BACKEND_NAME`
  configurables al principio del archivo; cada combinación escribe en su
  propia carpeta `output_<qubits>q_depth<depth>/`, sin pisar corridas
  anteriores. Reproducible en su procedimiento, no bit a bit (usa el
  bloque de Bitcoin más reciente en el momento de ejecutarlo, por
  diseño, igual que el resto del proyecto).
- `output_08q_depth16/` — primera corrida (conservadora, la prueba
  inicial contra hardware real).
- `output_12q_depth20/` — segunda corrida (parámetros "buenos", los
  mismos que usa el resto del proyecto en simulador).
- Cada carpeta `output_*/` contiene: `circuit_quantum.qasm` /
  `circuit_qiskit.qasm` (el circuito ejecutado, en QASM3, idéntico en
  ambas ramas dentro de esa corrida), `circuit_quantum.png` /
  `circuit_qiskit.png` (diagrama), `clean_image.png` /
  `attacked_image.png` (la foto atacada), y `metadata.json` con toda la
  procedencia numérica: semilla pública del circuito, counts observados
  en cada rama, XEB, ids y sha256 de las semillas validadas por XEB,
  resultado del ataque, y resultado completo de las dos defensas (voto +
  CERTIFY).

## Cómo reproducirlo

```
./.venv/bin/python3 hardware_comparison/run_comparison.py
```

Requiere credenciales de IBM Quantum Platform ya guardadas (ver
`nist_sts_validation/README.md`, sección de hardware real) y que
`REAL_BACKEND_NAME` en el script apunte a un backend al que tengas
acceso — comprobar antes con `QiskitRuntimeService().backends()` cuál
tiene menos cola. No reproduce el mismo circuito bit a bit (usa el
bloque de Bitcoin más reciente en el momento de ejecutarlo), pero sí
reproduce el mismo procedimiento end-to-end. **Antes de subir
`NUM_QUBITS` por encima de ~25-30, ver D4 en `docs/DECISIONS.md`**: el
cálculo del XEB simula el circuito ideal como vector de estado completo
(`rcs_xeb/xeb.py`), inviable en memoria bastante antes de esa cifra
(2³² amplitudes a 32 qubits, del orden de decenas de GB solo para el
vector de estado, antes de contar el diccionario de probabilidades que
también construye el código).
