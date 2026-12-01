# Fundamentos: preguntas técnicas

Respuestas a las preguntas técnicas más frecuentes sobre el sistema: qué
detecta la auditoría, por qué no mejora la defensa, por qué cuántica, por
qué RCS + XEB y por qué hace falta conectividad en rejilla. Las decisiones
se citan como D1…D26 (`docs/DECISIONS.md`).

## Auditoría, defensa y límites

- **"¿La auditoría detecta a un insider que lea la semilla antes de
  usarla?"** No. Detecta que se altere después la decisión, el ruido, la
  semilla o el orden. Quien tenga la clave del almacén puede leer una
  semilla aún no gastada y preparar un ataque a medida; eso se mitiga
  separando funciones, no con la auditoría. Por eso decimos "cualquier
  trampa se detecta", nunca "es imposible manipularlo".
- **"¿Lo de Tipton tiene que ver con IA?"** No: es el ejemplo real de un
  insider que controla un generador de azar y lo vuelve predecible sin que
  nadie lo note durante años. Es exactamente la amenaza que cubrimos:
  quien controla el ruido de la defensa. Fuente: caso Hot Lotto (Iowa);
  condenado en 2017 a hasta 25 años.
- **"¿Por qué no mejora el radio ni el ε?"** Porque esas garantías
  dependen de la distribución del ruido, no de su origen físico. Lo que
  añadimos es la auditabilidad de ese origen (D7).
- **"A 8 qubits, ¿no podéis falsificar el XEB?"** Sí, y lo decimos. Por
  eso la semilla no depende solo de la parte cuántica: los counts se
  sellan en dos autoridades de sellado de tiempo antes de que exista la
  ronda de drand con la que se combinan. Aunque alguien los falsificara,
  no podría elegir la semilla (D23). Las 30 semillas de hardware real de la
  reserva (lote del 2026-11-28) están generadas así y publicadas en el
  Rekor de producción: cualquiera puede comprobarlo.
- **"Si el operador puede fabricar los counts, ¿qué aporta la parte
  cuántica?"** Frente al operador, hoy nada que drand no dé ya, y lo
  decimos. Aporta frente a terceros: una fuente independiente de drand,
  cuyo supuesto (Shor) no comparte. Frente al operador hay dos salidas:
  escalar el circuito hasta que no se pueda simular a tiempo, o separar
  funciones, que el job cuántico lo lance alguien distinto de quien opera
  el modelo.
- **"¿Cómo sé que esos counts salieron de vuestro job en IBM?"** Con la
  cuenta se puede pedir el resultado del job y compararlo: en la semilla
  de ejemplo coinciden las 2000 tiradas (`ejemplo_auditoria.md`, 1b).
  Ojo: un `job_id` solo lo puede consultar la cuenta (instancia) que lo
  ejecutó; publicarlo no permite que cualquiera lo compruebe. Se puede dar
  acceso de solo lectura a un auditor o regulador, o IBM puede confirmarlo
  en una disputa. La verificación pública no depende de IBM: sellos, orden,
  recálculo y XEB. No demuestra que no pudiéramos fabricarlos, sí que no lo
  hicimos.
- **"¿Cuándo protegería la cuántica frente al operador?"** Lo hemos
  medido (`spoofing_cost/`): hoy se falsifica en 0,01 s; escalar nuestra
  cadena 1D no lo arregla, y con la conectividad de Heron tampoco. Con
  conectividad nativa en rejilla, unos 50-64 qubits entrarían en el
  régimen en el que Quantinuum certificó aleatoriedad. Es una estimación
  con un portátil como adversario: decirlo.
- **"¿La defensa funciona siempre?"** No. Con estos parámetros, entre la
  mitad y tres cuartas partes de las veces (`demo_examples/`: 4 de 9 con
  parejas elegidas por regla; barrido anterior: 70-75% en 20 parejas). El
  certificado formal no cubre este ataque; lo que lo frena es el voto.
- **"¿Por qué falla?"** "Smoothing solo garantiza robustez dentro de un
  radio, y nuestro ataque es unas diez veces mayor. Que funcione la mitad
  o tres cuartas partes de las veces es la fragilidad del ataque, no una
  garantía. Con un modelo entrenado con ruido y más datos el radio crece,
  pero ningún método de este tipo protege el 100%. Nuestra aportación no
  es la defensa, sino que su ruido sea auditable." Detalle en
  `demo_examples/README.md`.
- **"¿Sin confiar en nadie, de verdad?"** Sin confiar en el dispositivo
  ni en quien lo opera. Queda una suposición: que nadie pueda simular el
  circuito clásicamente a tiempo (por eso hace falta escala), y el
  verificador hace sus propios cálculos, con un superordenador a ese
  tamaño. Es una garantía computacional, como la de la criptografía, no
  absoluta.
- **"¿Por qué no usáis CURBy (NIST)?"** Porque es aleatoriedad pública:
  sirve para auditar, pero una defensa necesita ruido secreto mientras se
  usa. RCS da aleatoriedad privada certificada a distancia. Además, CURBy
  se podría añadir a la combinación de la semilla, igual que drand: suma
  otra fuente independiente.
- **"¿Por qué IBM, si Quantinuum ya lo hizo?"** Porque el modelo de uso es
  el ordenador cuántico en la nube, y lo que falta es que el hardware de
  la nube llegue a ese régimen. Hemos medido qué le falta a Heron (la
  conectividad, no solo los qubits). La certificación por RCS solo se ha
  hecho en iones atrapados; IBM acaba de sacar el hardware en rejilla
  (Nighthawk) que la haría posible en su nube. Ver "Fundamentos" abajo.
- **"¿Y DP-SGD?"** La misma fuente podría alimentar el entrenamiento con
  privacidad diferencial. No lo hemos implementado.

## Por qué cuántica, por qué RCS, por qué rejilla

Primero la
frase corta para decir en voz alta; debajo, el detalle por si insisten.

**1. "¿Por qué la cuántica es la única tecnología que puede llegar a
demostrar que el azar es genuino?"**
> "Cualquier azar clásico se puede reproducir si conoces su estado
> interno, así que siempre tienes que fiarte de alguien. La mecánica
> cuántica es la única en la que el resultado no existe antes de medirlo,
> y eso se puede verificar desde fuera."

- Un proceso clásico, incluido un generador físico de ruido térmico, se
  puede imitar con un programa determinista y una semilla secreta. Un
  buen CSPRNG pasa todos los tests estadísticos, pero quien conoce la
  semilla lo predice todo. Mirando solo la salida nunca puedes descartar
  una puerta trasera: te toca fiarte del fabricante o del operador.
- La cuántica permite comprobarlo sin mirar dentro del aparato, por dos
  vías:
  - **Test de Bell** (CURBy, NIST): si dos dispositivos separados violan
    la desigualdad de Bell, sus resultados no podían estar fijados de
    antemano. Comprobado sin lagunas experimentales en 2015. Es una
    garantía física.
  - **Muestreo certificado** (Aaronson–Hung; Quantinuum 2025; nuestra
    vía): se exigen muestras de un circuito aleatorio en pocos segundos.
    Un ordenador clásico no puede simularlo tan rápido, así que, si
    superan el XEB a tiempo, salieron de medidas cuánticas, que tienen
    entropía real. Es una garantía computacional.
- Matices que hay que decir si preguntan:
  - "Sin fiarse de nadie" no es sin supuestos. En la vía de Bell se
    supone que los dispositivos no se comunican durante la medida. En la
    vía RCS, que el adversario no puede simular el circuito a tiempo. En
    las dos se necesita una pequeña semilla inicial propia: se *expande*
    azar, no se crea de la nada.
  - Nosotros aún no estamos ahí. A 8 qubits el circuito se simula en
    milisegundos. Por eso decimos "puede llegar a demostrarlo": hoy es
    auditable; en el régimen de unos 50–60 qubits con conectividad en
    rejilla sería certificable.

**2. "¿Por qué RCS y no otro generador cuántico?"**
> "Usamos muestreo de circuitos aleatorios porque es la forma de azar
> cuántico que trae su propia prueba de origen y que se puede ejecutar en
> un ordenador de IBM. Hoy, a 8 qubits, esa prueba es un indicio
> auditable; a la escala en la que lo demostró Quantinuum, es un
> certificado."

| Opción | ¿Verificable desde fuera? | ¿Posible en IBM? |
|---|---|---|
| QRNG simple (Hadamard y medir) | No: indistinguible de un PRNG, hay que fiarse del aparato | Sí |
| Test de Bell (CURBy) | Sí, garantía física | No: necesita fotones entrelazados separados en el espacio |
| **RCS + XEB** | **Sí**, con los counts y el circuito | **Sí**, nativo de procesadores superconductores |

- Cómo funciona: un chip real produce con más frecuencia las salidas que
  la teoría dice que son más probables para ese circuito. El XEB mide ese
  sesgo: ≈ 0 con ruido uniforme o bits inventados; > 0 si salieron de
  ejecutar de verdad el circuito.
- Lo que aporta en nuestro sistema:
  1. **Prueba de origen adjunta.** Cada semilla va con sus counts y su
     circuito. Un auditor recalcula el XEB y puede contrastarlo con el job
     de IBM.
  2. **Control de calidad del hardware.** Si el chip va mal, el XEB cae y
     la semilla se rechaza (solo aceptamos [0,5, 1,5]). Un QRNG simple no
     avisaría.
  3. **Circuito único e imprevisible.** Rotaciones de ángulo continuo:
     cada circuito es nuevo y no hay respuestas precalculadas.
  4. **Mismo camino que la certificación.** Es el protocolo de Quantinuum
     y JPMorganChase. Falta escala y un reto con plazo; la infraestructura
     es la misma.
  5. **Encaja con las restricciones:** poco volumen (semilla + DRBG, D5),
     funciona en `AerSimulator` (D6), no replica el protocolo completo
     (D4).
- Lo que no aporta hoy: a 8 qubits se falsifica en milisegundos; y cuanto
  más difícil es falsificarlo, más caro es verificarlo. Por eso la semilla
  se combina con drand y Bitcoin y los counts se sellan antes (D23–D24).

**3. "¿Qué demostraron exactamente Quantinuum y JPMorganChase?"**
> "En 2025, JPMorganChase y Quantinuum certificaron 71.313 bits
> aleatorios con un ordenador cuántico de 56 qubits accedido por
> internet, verificados con cuatro superordenadores del Departamento de
> Energía de EE. UU."

Cifras comprobadas en el artículo (*Nature* 640, 343–348, abril de 2025;
arXiv 2503.20498, marzo de 2025):

| Dato | Valor |
|---|---|
| Hardware | Quantinuum H2-1, 56 qubits de iones atrapados, accedido por internet |
| Entropía certificada | **71.313 bits**, "bajo un adversario restringido y supuestos adicionales" |
| Plazo | Límite de **2,2 s de media por muestra**; consiguieron ~2,15 s (30.010 muestras en 64.641 s) |
| XEB | **≈ 0,32**; abortaban por debajo de 0,30 |
| Volumen | 60.952 circuitos enviados, 30.010 muestras válidas, **1.522 verificados** |
| Verificación | Frontier, Summit, Perlmutter y Polaris, **1,1 exaflops** sostenidos |
| Adversario | Ejemplo del artículo: un adversario de **4 veces Frontier** |
| Equipo | JPMorganChase, Quantinuum, Argonne, Oak Ridge, UT Austin y otras; IP Marco Pistoia |

- Qué demostraron: la primera aplicación práctica de la ventaja cuántica.
  Azar certificado a distancia, sin fiarse del operador del ordenador
  cuántico, y privado (solo lo conoce el cliente), a diferencia de CURBy o
  drand.
- Límites que ellos mismos reconocen: verificar es carísimo (con 1,1
  exaflops verificaron 1.522 de 60.952 circuitos), la garantía es
  computacional y frente a un adversario acotado, y es una prueba de
  concepto, no un producto.
- Cómo encaja con nosotros: tomamos su familia de protocolo y su
  argumento. Nos quedamos cortos en escala, reto con plazo y verificación.
  Añadimos lo que ellos no hacen: llevar ese azar a una IA, sellarlo en
  público antes de usarlo (TSA y Rekor) y registrar cada decisión para
  que cualquiera la recalcule.

**4. "¿Y qué está haciendo IBM con certified randomness?"**
> "Quantinuum demostró el azar certificado en 2025; IBM ya tiene el
> hardware en rejilla que nuestra curva dice que hace falta. Nuestra
> infraestructura está lista para cuando ese régimen llegue a IBM."

- No hemos encontrado ningún experimento de *certified randomness* por
  RCS hecho por IBM, ni ningún producto con ese nombre.
- **Ventaja verificable (julio de 2026, preprints sin revisión por
  pares).** Tres trabajos sobre Heron (156 qubits). El de la Universidad
  de Chicago es una variante de RCS: 70 qubits y 468 puertas no-Clifford,
  con una fidelidad mínima de 0,284 al 95 % de confianza, a costa de unas
  860 veces más ejecuciones. Certifican que el cálculo salió bien, **no**
  que la salida sea azar impredecible. Hay críticas (IEEE Spectrum): el
  problema está diseñado para poder verificarse y es caro.
- **Quantum Advantage Tracker**, con Algorithmiq, Flatiron y BlueQubit,
  para que la comunidad valide afirmaciones de ventaja. El objetivo de IBM
  era tener ventaja verificada a finales de 2026; no hemos encontrado
  ninguna confirmada.
- **Nighthawk**: 120 qubits en rejilla cuadrada, cada uno con 4 vecinos y
  218 acopladores, frente al *heavy-hex* de Heron. La r2 está disponible
  en la nube según IBM; la r3 (dos procesadores, 1.040 qubits) está
  anunciada para 2027. Es el tipo de hardware que pide nuestra curva.
- Terceros sobre hardware de IBM: Nath y colaboradores (2025) generaron
  azar certificado con un test de **Leggett-Garg** sobre un qubit (no
  Bell, no RCS). Los autores dicen que no está libre de lagunas, y usaron
  backends ya retirados.

**5. "¿Por qué no lo habéis probado en Nighthawk?"**
> "Porque no está en el plan abierto. Trabajamos en Heron, que es lo que
> el plan abierto da."

- Comprobado el 2026-11-29: la cuenta (plan "open") solo ve tres Heron r2
  de 156 qubits: `ibm_fez`, `ibm_kingston` y `ibm_marrakesh`. Lo más
  probable es que Nighthawk esté reservado a planes de pago o a socios de
  la IBM Quantum Network.
- La curva se queda como hoja de ruta, no como "hardware disponible hoy
  para nosotros".

**6. "¿Por qué tienen que ser en rejilla el hardware y el circuito?"**
> "Es como barajar cartas. Si solo puedes intercambiar cartas vecinas en
> una fila, necesitas muchísimas pasadas para mezclar bien, y para
> entonces las cartas ya están gastadas. Con los cuatro vecinos de una
> cuadrícula, mezclas en pocas pasadas, antes de que se gasten."

- No tiene que ser exactamente una rejilla: hace falta conectividad alta.
  Hay una carrera entre lo rápido que el circuito se vuelve imposible de
  simular y lo rápido que el ruido destruye la señal.
- **Qué hace difícil simular:** los mejores simuladores (MPS, redes
  tensoriales) parten el sistema en dos mitades, y su coste crece
  exponencialmente con el entrelazamiento que cruza el corte. Cada puerta
  de dos qubits que cruza el corte añade como mucho un "bit".
- **Cadena 1D** (nuestro circuito de 8 qubits): el corte lo cruza un solo
  enlace. Para que sea difícil, la profundidad tiene que ser del orden del
  número de qubits, es decir, del orden de n² puertas.
- **Rejilla 2D** (√n × √n): el corte lo cruzan √n enlaces. Basta una
  profundidad del orden de √n; para 64 qubits, unas 8–10 capas.
- **El ruido:** la señal del XEB decae como (fidelidad)^(número de
  puertas). En 1D, cuando por fin es difícil de simular, el XEB ya es
  ≈ 0. En 2D se vuelve difícil con pocas puertas, mientras aún queda
  señal: rejilla nativa de 49–64 qubits con XEB de 0,06–0,13
  (`spoofing_cost/`).
- **Heron:** es *heavy-hex*, con 2 o 3 vecinos por qubit. Un circuito en
  rejilla necesita SWAP (3 puertas de dos qubits cada uno), que añaden
  ruido sin añadir dificultad útil, y el XEB se hunde antes. Un circuito
  *heavy-hex* nativo está a medio camino; nuestra curva no modela ese
  caso.
- **Quantinuum:** sus iones se mueven físicamente, así que tiene
  conectividad todos con todos, aún mejor que una rejilla. Por eso le
  bastaron 56 qubits. En chips superconductores, con qubits fijos, la
  rejilla de 4 vecinos es lo mínimo razonable.

**7. "Entonces, ¿se trata de que el entrelazamiento haga crecer el tiempo
de simulación?"**
> "El entrelazamiento hace que el coste de simular crezca
> exponencialmente; la conectividad hace que ese crecimiento ocurra antes
> de que el ruido borre la señal; y el umbral se cruza cuando simular
> tarda más que la ventana de respuesta."

- Sí, con un matiz: la simulación tiene que ser lenta **mientras el chip
  todavía da señal**.
- El objetivo es superar la **ventana de respuesta**. Si el chip responde
  en unos 23 s (nuestra mediana honesta) y un falsificador necesita horas,
  no puede fabricar a tiempo unos counts con buen XEB.
- Nuestra curva usa solo métodos exactos (statevector y MPS). Hay
  simuladores aproximados que aprovechan el ruido del chip: si el XEB
  honesto es bajo (0,06), al falsificador le basta igualar esa fidelidad
  baja, y eso puede ser más barato. Por eso 50–64 qubits es una **cota
  optimista** del umbral, no una garantía.

**Fuentes de esta sección**
- [Nature 2025, Quantinuum y JPMorganChase (arXiv 2503.20498)](https://arxiv.org/abs/2503.20498)
- [ORNL: Quantum computing experiment realizes verifiably random number](https://www.olcf.ornl.gov/2025/05/05/quantum-computing-experiment-realizes-verifiably-random-number/)
- [IEEE Spectrum: IBM Verifiable Quantum Advantage On Noisy Hardware](https://spectrum.ieee.org/ibm-verifiable-quantum-advantage)
- [IBM blog: Nighthawk r2](https://www.ibm.com/quantum/blog/nighthawk-r2)
- [IBM newsroom: nuevos procesadores, noviembre de 2025](https://newsroom.ibm.com/2025-11-12-ibm-delivers-new-quantum-processors,-software,-and-algorithm-breakthroughs-on-path-to-advantage-and-fault-tolerance)
- [arXiv 2502.02973: azar certificado con Leggett-Garg en IBM](https://arxiv.org/html/2502.02973)
