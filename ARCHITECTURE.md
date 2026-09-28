# ARCHITECTURE.md

## Pipeline end-to-end

```
Semilla QRNG (Hadamard + medición)
        │
        ▼
Circuitos RCS en QPU IBM (Heron / Nighthawk)
        │
        ▼
Verificación XEB (cross-entropy benchmarking)
        │
        ▼
DRBG sembrado (expande a volumen necesario)
        │
        ├──────────────┐
        ▼              ▼
  Entrenamiento    Inferencia
  (DP-SGD)         (Randomized Smoothing)
        │              │
        ▼              ▼
  Modelo con        Predicción con
  privacidad        robustez
  garantizada       certificada
```

## Bloque 1 — Randomness auditable sobre hardware de IBM

**Objetivo de investigación**: comprobar si el esquema de certificación vía
Random Circuit Sampling (RCS), demostrado originalmente sobre iones
atrapados (Quantinuum H2-1, Nature 2025, JPMorganChase), se sostiene sobre
la arquitectura superconductora de IBM.

**Por qué XEB y no el protocolo completo**: el protocolo original de
Certified Randomness necesita verificación clásica con supercomputadores —
inviable en el tiempo de un hackathon. La alternativa factible y bien
establecida es **cross-entropy benchmarking**, la misma métrica usada en la
demo de supremacía cuántica de Google (Sycamore). No es "certificación
criptográfica completa", es "evidencia de calidad de muestreo" — así debe
llamarse en el pitch para no sobre-prometer.

**Parámetros de diseño**:
- 15–25 qubits, profundidad moderada (10–20 capas de puertas aleatorias de
  un qubit + entrelazamiento en patrón tipo ajedrez).
- El límite de qubits viene dado por la necesidad de simular clásicamente
  la distribución ideal para calcular el XEB score (factible hasta
  ~25–30 qubits con simulación de vector de estado).
- Elegir backend disponible en el evento (Heron r1/r2 probablemente,
  Nighthawk si hay acceso premium). Colas de Heron suelen ser más cortas —
  reservarlo para iteración.

**Flujo de ejecución recomendado**:
1. Diseñar y validar el generador de circuitos + cálculo de XEB en
   `AerSimulator` con modelo de ruido del backend objetivo (sin gastar cola
   real).
2. Enviar en modo batch vía Qiskit Runtime Sampler (agrupar muchas
   instancias de circuito y shots en un solo envío).
3. Calcular XEB fidelity comparando resultados reales vs. simulación ideal.
4. Los bitstrings que superan el umbral de fidelidad se convierten en la
   semilla validada por XEB.

**Decisión de diseño clave**: el backend (simulador vs. QPU real) debe ser
un parámetro intercambiable desde el primer commit, para poder desarrollar
y depurar el 90% del pipeline sin tocar la cola del evento.

## Bloque 2 — Puente hacia volumen de datos (DRBG + gestión de semillas)

**Problema que resuelve**: ni DP-SGD ni randomized smoothing pueden
alimentarse bit a bit desde una cola cloud de IBM — necesitan mucho ruido
(órdenes de magnitud más que lo que un experimento de RCS puede certificar:
el experimento original de Quantinuum/JPMorganChase certificó del orden de
71.000 bits en todo el protocolo).

**Solución**: la semilla validada por XEB (unos cientos de bits) resiembra
periódicamente un **DRBG** (generador determinista de bits aleatorios, tipo
NIST SP 800-90) que expande esa semilla al volumen necesario. Es el mismo
patrón que usan los HSMs reales: fuente física lenta rellenando un pool de
entropía, consumo rápido y controlado desde ese pool.

**Lo que se guarda en reserva es la semilla, no el ruido**: generar y
guardar "mucho ruido cuántico" no es factible por el problema de escala de
arriba. Lo correcto es generar y reservar **varias semillas validadas por
XEB**
(pocos cientos de bits cada una) y resembrar el DRBG cuando se agota una
ventana de uso.

**Requisito de seguridad no negociable**: las semillas en reserva deben
tratarse como material criptográfico:
- Cifrar la reserva en reposo.
- Consumir cada semilla una sola vez y marcarla como gastada.
- No dejar semillas sin usar accesibles más tiempo del estrictamente
  necesario.
- Si un atacante puede leer una semilla antes de que se consuma, puede
  predecir todo el ruido futuro derivado de ella — rompiendo la garantía
  central del proyecto por la puerta de atrás.

## Bloque 3a — Entrenamiento: DP-SGD (mención, no implementado — ver D13)

- Técnica: differentially private stochastic gradient descent — se
  inyecta ruido calibrado (Gaussiano) en los gradientes durante el
  entrenamiento de un modelo de reconocimiento facial.
- Garantía: ningún dato de entrenamiento individual (rostro) puede
  reconstruirse o inferirse a partir del modelo final.
- Rol de la randomness auditable: fuente del ruido inyectado en cada paso
  de descenso de gradiente, vía el DRBG del Bloque 2.
- Nota honesta a mantener en el pitch: el ε de privacidad no mejora
  numéricamente por usar randomness auditable frente a un buen CSPRNG; lo
  que mejora es la auditabilidad frente a manipulación del generador.
- **Alcance para el hackathon (D13)**: se queda en diseño/mención, no se
  implementa. Sustituir el generador de ruido interno de una librería de
  DP-SGD (Opacus/TF Privacy) por nuestro DRBG es una integración incierta
  con el tiempo disponible, y mezclarla con smoothing en el pitch diluye
  el storytelling (mismo vector de ataque — biometría — pero momento de
  aplicación distinto: entrenamiento vs. inferencia). Se menciona como
  extensión natural del mismo pipeline, sin demo funcionando.

## Bloque 3b — Inferencia: Randomized Smoothing

- Técnica: Cohen et al. — se añaden múltiples copias con ruido Gaussiano a
  cada imagen de entrada y se vota entre las predicciones; si la predicción
  se mantiene estable bajo el ruido, se certifica un radio de robustez.
- Amenaza que mitiga: ataques adversarios físicos/digitales sobre el
  clasificador (ver casos de referencia en SYSTEM_OVERVIEW.md — gafas de
  Sharif et al., señal de stop de Eykholt et al.).
- Rol de la randomness auditable: fuente del ruido añadido a cada copia
  de la imagen en inferencia, vía el DRBG del Bloque 2.
- Límite explícito a comunicar: smoothing certifica robustez frente a
  *perturbaciones* de la imagen, NO frente a ataques de *spoofing* físico
  (fotos, cabezas 3D impresas — ver caso Forbes/Android 2018). Son amenazas
  distintas con defensas distintas; no mezclar en el pitch.

## Referencias externas citadas en el diseño

- Goodfellow, Shlens, Szegedy — "Explaining and Harnessing Adversarial
  Examples", ICLR 2015 (panda → gibón).
- Eykholt et al. — "Robust Physical-World Attacks on Deep Learning Visual
  Classification", CVPR 2018 (señal de stop).
- Sharif et al. — "Accessorize to a Crime", CCS 2016 (gafas adversarias).
- Cohen et al. — randomized smoothing con garantías certificadas de
  robustez.
- Quantinuum / JPMorganChase — Certified Randomness vía Random Circuit
  Sampling, Nature 2025; extensión de Verifiable Random Sampling (VRS) con
  semilla pública derivada de hash de blockchain.
- Mironov — "On Significance of the Least Significant Bits for Differential
  Privacy", 2012 (por qué los bugs de implementación numérica rompen DP
  independientemente de la calidad del generador de aleatoriedad).
