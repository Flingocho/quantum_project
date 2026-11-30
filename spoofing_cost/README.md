# Curva de coste de falsificación

¿A partir de qué tamaño de circuito deja la parte cuántica de poder
falsificarse dentro de la ventana de tiempo que tendría el operador? Es la
pregunta que decide si la cuántica puede proteger también frente a quien
opera el sistema (ver "A quién protege la parte cuántica" en
`docs/project.md`). Experimento del 2026-11-28, solo simulador y calibración
guardada (D6), sin hardware.

![Curva de coste de falsificación](spoofing_cost_curve.png)

```bash
./.venv/bin/python3 spoofing_cost/spoofing_cost_curve.py               # mide (~20 min)
./.venv/bin/python3 spoofing_cost/spoofing_cost_curve.py --model-only  # solo el modelo de hardware
./.venv/bin/python3 spoofing_cost/plot_spoofing_cost.py                # rehace el gráfico
```

Datos completos en `results.json`.

## Qué se mide

- **Falsificar** = simular el circuito en un ordenador clásico y sacar
  2000 muestras de la distribución ideal (dan un XEB incluso mejor que el
  hardware real). Dos métodos: vector de estado (exponencial en qubits) y
  *matrix product states*, MPS (exponencial en entrelazamiento).
- **Ventana** = latencia real de un job honesto en IBM, desde que se fija
  el reto hasta el resultado, sobre los 65 jobs de
  `seed_pool/generation_log.json`: **mediana 23,5 s**, mínimo 9,3 s. Un
  falsificador que tarde menos no se distingue de una ejecución honesta.
- **XEB esperado en hardware** = modelo de fidelidad digital (producto de
  las fidelidades de cada puerta y medida del circuito transpilado), con
  la calibración de `ibm_marrakesh` que trae `FakeMarrakesh`. Contraste
  con lo medido: 8 qubits, modelo 0,80 frente a 0,93 medido; 12 qubits
  (profundidad 20), modelo 0,66 frente a 0,57. La deriva de un día a otro
  (D22) es mayor que esa diferencia.

## Resultados (portátil, 16 hilos, profundidad 16)

| Circuito | Método | Tiempo de falsificar |
|---|---|---|
| Cadena 1D, 8 qubits (**la reserva actual**) | vector de estado | **0,01 s** (2000 veces por debajo de la ventana) |
| Cadena 1D, 24 / 26 / 28 qubits | vector de estado | 7 s / 29 s / 121 s |
| Cadena 1D, 16 / 32 / 64 qubits | MPS | 6 s / 59 s / 186 s; 128 qubits > 240 s |
| Cadena 1D, 32 qubits, profundidad 16 / 24 | MPS | 59 s / > 240 s |
| Rejilla 2D, 9 / 16 / 25 qubits | vector de estado | 0,01 s / 0,02 s / 12 s |
| Rejilla 2D, 16 / 25 qubits | MPS | 11 s / > 240 s |

| Circuito (profundidad 16) | XEB esperado |
|---|---|
| Cadena 1D en Heron: 8 / 24 / 32 / 48 qubits | 0,80 / 0,52 / 0,38 / 0,16 |
| Rejilla 2D en Heron (con SWAP): 16 / 25 / 36 qubits | 0,27 / 0,025 / 0,001 |
| Rejilla 2D nativa, sin SWAP (estimación): 25 / 36 / 49 / 64 qubits | 0,36 / 0,22 / 0,13 / 0,06 |

## Conclusiones

1. **Hoy (cadena 1D, 8 qubits) falsificar cuesta 0,01 s**, unas 2000 veces
   menos que la ventana. Confirma con números lo que ya decía `docs/project.md`.
2. **Escalar la cadena 1D no sirve.** Con MPS el coste crece de forma
   polinómica con los qubits (de 32 a 64 qubits, solo ×3,2): un adversario
   con un clúster la falsifica a cualquier tamaño. En 1D, la dificultad la
   da la profundidad (32 qubits: 59 s a profundidad 16, más de 240 s a 24),
   pero el XEB del hardware también cae con la profundidad.
3. **En Heron, la rejilla 2D no tiene un punto útil.** Heron es heavy-hex
   (grado máximo 3) y el transpilador mete SWAP: 25 qubits en rejilla pasan
   de 160 puertas de dos qubits a 670, y el XEB cae a 0,025. No hay ningún
   tamaño que sea a la vez difícil de falsificar y detectable.
4. **Con conectividad nativa en rejilla, sí aparece.** Con las mismas tasas
   de error de Heron pero sin SWAP, 49–64 qubits a profundidad 16 darían un
   XEB de 0,13–0,06, detectable con unas decenas de miles de tiradas. Es
   un tamaño comparable al de la demostración de Quantinuum/JPMorganChase
   (56 qubits). IBM ha anunciado procesadores con acoplamiento en rejilla
   cuadrada (Nighthawk); la estimación es lo que cambiaría la
   conectividad, no la calibración de ningún chip real.
5. **Ahí la verificación también exige un supercomputador** (D4): a 50–64
   qubits el XEB no se calcula en un portátil. Es una hoja de ruta, no algo
   que este proyecto pueda ejecutar.

**Frase defendible**: "hoy la parte cuántica se falsifica en una centésima
de segundo, y lo hemos medido. Escalar nuestra cadena no lo arregla; con
la conectividad de Heron tampoco. Con conectividad nativa en rejilla, unos
50–64 qubits entrarían en el régimen en el que Quantinuum certificó
aleatoriedad: ahí la cuántica protegería también frente al operador, y
nuestro pipeline ya tiene la estructura (compromiso sellado antes de
drand, D23–D24) para usarlo".

## Limitaciones (decirlas siempre que se citen estos números)

- **Portátil, no adversario real.** Un clúster o GPUs falsifican órdenes de
  magnitud más rápido. Los tamaños "seguros" que salen aquí son una cota
  optimista para el defensor.
- **Solo se miden dos métodos exactos.** Un falsificador solo necesita
  igualar el XEB del hardware, no 1: con XEB objetivo bajo (0,06–0,13),
  los métodos aproximados (redes de tensores con fidelidad reducida,
  simular trozos del circuito por separado) son mucho más baratos. Es el
  motivo por el que la demostración de Sycamore (XEB ≈ 0,002) acabó
  falsificándose. Cuanto más alto el XEB del hardware, más caro le resulta.
- **El modelo de hardware es una estimación** (Arute et al. 2019), con una
  calibración guardada que puede estar desfasada (D22). La calibración
  marca algunos acopladores como defectuosos (error = 1); se sustituyen por
  la mediana, porque una ejecución real los evitaría, y se cuenta cuántos
  hay en `results.json`.
- **La rejilla 2D nativa es hipotética**: tasas de error medianas de Heron
  aplicadas a una conectividad que Heron no tiene.

## Verificación en un portátil con GPU

Cuánto cuesta verificar (no falsificar) en una RTX 3060 Laptop: un circuito
de 49 qubits en rejilla se verifica en unas 4–5 h con redes tensoriales.
Ver [`gpu_verification/`](gpu_verification/README.md).
