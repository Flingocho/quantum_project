# Prueba en IBM Nighthawk

¿Es viable un piloto de ~49 qubits en Nighthawk? Es decir, ¿se puede
detectar la señal, verificarla con nuestros medios y no falsificarla en
la ventana que tendría un atacante? Esta prueba mide los cuatro números
que hasta ahora solo estaban estimados:

| # | Qué se mide | Estimación previa | Qué decide |
|---|---|---|---|
| 1 | XEB real a 36, 42 y 49 qubits (rejilla, profundidad 16) | 0,08–0,12 a 49 qubits (`../xeb_native/`) | Si la señal se detecta y cuánto cuesta verificarla |
| 2 | Error efectivo por puerta de dos qubits | 0,64 % en Heron | Extrapolar a otros tamaños sin pagar más |
| 3 | Cronómetro: de la ronda de drand al resultado | mediana 23,5 s en Heron (plan abierto) | La ventana del atacante (insider) |
| 4 | Segundos facturados por medición y por trabajo | ~0,36 ms por medición en Heron | Coste por semilla en un piloto |

No genera semillas, no consume la reserva y no escribe en Rekor.

## Criterios de decisión (fijados antes de medir)

- **Piloto de 49 qubits viable**: XEB a 49 qubits ≥ 0,05 con ≥ 3σ,
  mediana del cronómetro ≤ 30 s y verificación de una semilla en ≤ 10 h
  de GPU.
- **Piloto a 42 qubits**: si a 49 no llega a 3σ y a 42 sí.
- **Nighthawk no aporta todavía**: si su error efectivo por puerta es peor
  que el de Heron.

`analizar.py` aplica exactamente estos criterios.

## Fases

| Fase | Comando | Qué hace | Coste previsto |
|---|---|---|---|
| 0 | `inspeccionar` | Backends visibles, zona de rejilla con mejor fidelidad prevista, comprobación de que no hay SWAP, coste previsto | gratis |
| 1 | `calibrar` | Dos trabajos de 16 qubits (500 y 2×2000 mediciones): separa coste fijo y coste por medición | ~2–4 s |
| 2 | `principal` | Un trabajo: escalera 16/25 qubits a profundidad 8 y 16, y 36/42/49 qubits a profundidad 16; 2 circuitos de cada, 2000 mediciones | ~10–14 s |
| 3 | `cronometro` | 5 veces: esperar ronda de drand → circuito de 49 qubits derivado de ella → transpilar → enviar → resultado (modo trabajo, no sesión) | ~5–8 s |
| extra | `rejilla8` | Un trabajo: 2 circuitos 8×8 (64 qubits) a profundidad 16, 10.500 mediciones cada uno → error efectivo a 64 qubits | ~4 s |

Previsto con el coste de Heron: ~13 s (~18 €). Con el modelo
conservador que se usa antes de medir: ~42 s. La fase 1 lo sustituye por
el coste medido.

## Tope de gasto (50 €)

1. **En IBM Cloud**: límite de coste en la instancia (lo pone el usuario).
2. **En el script**: `gasto.json` registra los segundos que factura IBM.
   Antes de cada trabajo se estima su coste (margen del 20 %) y no se
   envía si lo gastado más la estimación supera 30 s (~44 € a 1,10 $/€;
   IBM puede redondear).
3. **Por trabajo**: `max_execution_time` de IBM a 1,5× la estimación (sin
   pasar de lo que queda): si un trabajo se alarga, IBM lo cancela.
4. Sin `--gastar` no se envía nada a IBM: solo se muestra el plan y el
   coste.
5. La fase 2 exige haber hecho la fase 1. El cronómetro se para solo
   cuando ya no hay presupuesto.

## Cómo se ejecuta

```bash
# Ensayo completo (D6): FakeNighthawk + AerSimulator
python spoofing_cost/nighthawk/prueba.py inspeccionar --simulador
python spoofing_cost/nighthawk/prueba.py calibrar --simulador
python spoofing_cost/nighthawk/prueba.py principal --simulador
python spoofing_cost/nighthawk/prueba.py cronometro --simulador

# Hardware real (cuenta Pay-As-You-Go guardada con QiskitRuntimeService.save_account)
python spoofing_cost/nighthawk/prueba.py inspeccionar
python spoofing_cost/nighthawk/prueba.py calibrar --gastar
python spoofing_cost/nighthawk/prueba.py principal --gastar
python spoofing_cost/nighthawk/prueba.py cronometro --gastar

# Verificación (GPU) y conclusiones
PYTHONPATH=<carpeta con quimb y cotengra> \
python spoofing_cost/nighthawk/verificar.py spoofing_cost/nighthawk/resultados/{calibrar,principal}_<backend>.json
python spoofing_cost/nighthawk/analizar.py <backend>
```

`verificar.py` usa vector de estado en GPU hasta 27 qubits (todas las
mediciones, XEB normalizado) y red tensorial por encima (1000 mediciones
al azar por circuito, XEB lineal). Guarda cada amplitud según la calcula:
si se corta, se reanuda donde se quedó. `--cotejar` compara las dos
técnicas en circuitos pequeños; `--bench 7x7` mide el tiempo por
amplitud.

quimb y cotengra no están en el entorno del proyecto:
`pip install --target <carpeta> quimb cotengra`.

## Ficheros

- `comun.py`: circuitos (los de `../spoofing_cost_curve.py`), elección de
  zona, presupuesto y ejecución.
- `prueba.py`: las fases 0–3.
- `verificar.py`: XEB.
- `analizar.py`: conclusiones con los criterios de arriba.
- `resultados/`: mediciones, verificaciones y conclusiones;
  `amplitudes/` guarda las probabilidades calculadas (reproducibles).

## Ensayo en simulador (2 dic 2026)

Las cuatro fases, la verificación y el análisis, de punta a punta, sobre
`FakeNighthawk` (rejilla 10×12, CZ):

- Hay zona nativa para todos los tamaños, sin ningún SWAP. La de 7×7 se
  elige por fidelidad prevista: todas las de este chip de referencia tocan
  alguna lectura mala.
- La red tensorial coincide con el vector de estado (error relativo
  ≤ 4·10⁻⁶): orden de bits y cálculo correctos.
- El ajuste recupera un error por puerta del 0,28 %, y el modelo de ruido
  tiene una mediana del 0,27 %.
- Verificación medida en la RTX 3060 (con la máquina libre): 0,4 s por
  amplitud a 36 qubits y 8 s a 49 → 2000 muestras a 49 qubits en ~4,5 h.
  Con la CPU ocupada o intermedios de 2²⁶ es hasta 25 veces más lento.
- El tope bloquea un envío que se pasaría, y la decisión se probó con
  datos sintéticos de 42 y 49 qubits en los tres casos.

## 8×8 en `ibm_phoenix` (2 dic 2026)

- En Nighthawk r2 cualquier zona 8×8 pasa por un qubit sin acopladores
  buenos en el centro del chip (`ibm_phoenix`: qubit 62; `ibm_chicago`:
  qubit 64). `elegir_zona(..., max_aislados=1)` lo admite: ese qubit solo
  recibe puertas de un qubit. Zona elegida: 424 CZ, 6 acopladores omitidos.
- Trabajo `dc85nhhh8vic73c8l2e0`: 2 × 10.500 mediciones, 4 s facturados.
  Total de la prueba: 23 s (~33,5 €).
- Un qubit aislado sale casi ideal y su distribución no es de Porter-Thomas:
  sesga la XEB lineal (en el primer circuito, la ideal sería ~2,2 en vez de
  1). `verificar.py` da además la XEB de los 63 qubits entrelazados
  (`xeb_sin_aislados`), que es la que mide el error.
- Verificación (5.000 amplitudes por circuito, ~4,5–6 s cada una en la RTX
  3060, `resultados/verificacion_rejilla8_ibm_phoenix.json`), XEB de los 63
  qubits entrelazados: 0,009 ± 0,014 y 0,063 ± 0,016; **combinada
  0,033 ± 0,010 (3,2σ)**. La diferencia entre circuitos (2,6σ) es compatible
  con fluctuación estadística; se descartó un problema de precisión
  recalculando 6 amplitudes en complex128 (diferencia relativa ≤ 9·10⁻⁶).
  Sin la corrección del qubit aislado, la XEB lineal del primer circuito
  saldría 0,59 (falsa).
- Error efectivo por puerta de dos qubits a 64 qubits: **~0,65 %**
  (0,58–0,73 %), el mismo que a 36–49 qubits: no empeora al ampliar la zona.

## Límites

- En el simulador no se pueden muestrear 36–49 qubits con ruido: se
  ejecutan tamaños pequeños y los reales solo se transpilan. Los errores
  de `FakeNighthawk` no son representativos (lo dice IBM): el ensayo
  prueba el código, no predice el resultado.
- El cronómetro mide nuestra latencia (cola de IBM incluida) en modo
  trabajo; en sesión sería menor, pero se factura el tiempo de reloj.
- Medir el XEB no prueba que no se pueda falsificar frente a un
  adversario fuerte: mide la señal y la ventana en las que se apoya ese
  argumento (ver `../README.md`).
