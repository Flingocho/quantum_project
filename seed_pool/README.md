# Reserva de semillas validadas por XEB para la demo en vivo

Esta carpeta genera y documenta una **reserva real** de semillas
validadas por XEB desde hardware de IBM, guardada en la reserva cifrada de
consumo único que ya define `seed_management/store.py` (D5/D12 en
`docs/DECISIONS.md`, reglas no negociables en `../AGENTS.md`).

## Por qué existe esto, aparte de `hardware_comparison/`

`hardware_comparison/` es un experimento de análisis — genera semillas
para medirlas y compararlas, y las documenta sin volver a poder
consumirlas (solo queda su sha256, nunca los bits). Esta carpeta es
distinta: genera semillas **operativas**, pensadas para consumirse de
verdad — durante ensayos de la demo o en el pitch en vivo — sin
necesitar una llamada de red a IBM Quantum Platform ni depender de la
cola real en el momento de presentar. Es la aplicación práctica del
propio diseño del proyecto (D5): validar semillas de antemano,
guardarlas cifradas, consumir una a la vez.

## Estado actual de la reserva (2026-09-28) — séptima corrida (dos lotes bajo D22)

`generate_pool.py` combina, desde D19, cada semilla con una ronda de
drand y con el hash de Bitcoin (`SHA-512(counts_cuánticos ‖
ronda_de_drand ‖ hash_de_bitcoin)`), en el orden corregido por D20
(circuito ejecutado antes de pedir drand — ver el razonamiento completo
en la cabecera del script). Desde D22, el backend ya no se elige por
cola más corta ni a mano: se elige por código, transpilando el circuito
contra cada candidato (`ibm_marrakesh`, `ibm_kingston`, `ibm_fez`) y
comparando el error medio de los acopladores físicos concretos que el
transpilador asignaría a ESE circuito en cada uno — no el promedio de
todo el chip (ver `docs/DECISIONS.md`, D22, para por qué el promedio de
chip es un mal predictor). Las seis corridas anteriores (ver
"Historial" más abajo) tuvieron problemas distintos, cada uno corregido
antes de seguir. Esta séptima corrida —dos lotes de 20 intentos fijos
cada uno, lanzados consecutivamente el mismo día bajo la regla D22— es
la que deja la reserva en su estado actual.

| | |
|---|---|
| Intentos (fijos, comprometidos antes de empezar) | 40 (dos lotes de 20) |
| Validadas | **4/40 (10%)** — lote 1: 1/20, lote 2: 3/20 |
| Rango de XEB (validadas) | 0.5717 – 0.6882 |
| Rango de XEB (rechazadas) | 0.15 – 0.32 |
| Backend | `ibm_marrakesh` (elegido por código vía D22 en las 40, no a mano) |
| Fuentes combinadas por semilla | medición cuántica + ronda de drand + hash de Bitcoin, orden corregido (D20) |

**Hallazgo de esta corrida, no buscado**: la regla D22 eligió
`ibm_marrakesh` las 40 veces (mismo snapshot de calibración durante toda
la ventana de ~22 minutos que duraron los dos lotes), pero el
rendimiento real fue mucho peor que en cualquier corrida anterior de
`ibm_marrakesh` en solitario (10/10, 7/8, 3/4). Ni siquiera una regla
objetiva basada en calibración del layout físico específico garantiza
buen rendimiento, porque el snapshot de calibración que publica IBM no
se actualiza de forma continua — puede quedar desfasado frente al
estado real del dispositivo durante varios minutos seguidos. Sigue
siendo la mejor política verificable disponible (objetiva, fijada de
antemano, aplicada por código), no una predicción fiable del
rendimiento en el momento exacto de ejecutar. Detalle completo en D22
(`docs/DECISIONS.md`).

## Cuota real — corregida (ver por qué más abajo)

**195.0 segundos**, verificados con precisión contra la API de
facturación de IBM (`job.metrics()['usage']['qpu_charge_time_seconds']`
por cada `job_id`) sobre los 65 trabajos de las corridas segunda a
séptima (todas ya con `job_id` registrado). Más una estimación de ~36s
(mismo orden de magnitud, ~3s/trabajo) para los 12 trabajos de la
primera corrida y de `hardware_comparison/`, anteriores a esa captura.
**Total: del orden de 230s de los 600s disponibles (~38%)** — muy por
debajo de las cifras citadas en versiones anteriores de este documento
con el método de medición equivocado.

**Por qué las cifras anteriores estaban mal**: este proyecto medía el
tiempo transcurrido entre enviar un job y recibir su resultado
(`time.perf_counter()` alrededor de la llamada bloqueante), que incluye
el tiempo de cola. IBM no descuenta el tiempo de cola del presupuesto de
10 minutos, solo el tiempo de ejecución real en el procesador. Un job
concreto de la quinta corrida, medido por el script en 2074.6 segundos
de "tiempo transcurrido" (~35 minutos, por una cola de `ibm_marrakesh`
más cargada de lo normal ese momento), facturó exactamente **3
segundos** reales. El error se detectó al revisar ese caso extremo, no
se asumió que las cifras anteriores fueran correctas.

## Historial completo — siete corridas, cinco problemas distintos corregidos

**1ª corrida** (mañana): 10/10 validaron contra `ibm_marrakesh`, XEB
0.793-0.891 — proceso original, sin `job_id`/timestamp ni intentos
fijos. Una revisión externa señaló dos huecos (D18): XEB falsificable
sin registro de qué trabajo se ejecutó y cuándo; reintentos silenciosos
hasta conseguir un número objetivo de semillas, indistinguible de
selección retrospectiva favorable.

**2ª corrida** (tarde, proceso ya corregido, antes de D19): 5 intentos
fijos contra `ibm_kingston` (cola más corta ese momento) — **0/5**. XEB
0.356-0.457 las cinco veces (mismo circuito exacto). Latencia
bloque→envío: 2.96-5.47s.

**3ª corrida** (esa misma tarde, D19 ya implementado): 8 intentos fijos
contra `ibm_marrakesh`, combinando drand — **7/8** validaron, XEB
0.50-0.72. Se detectó después que el orden de combinación (drand pedido
antes de ejecutar el circuito) era vulnerable — el operador controla de
hecho los counts a esta escala (D18), así que podría haber fabricado
counts a conveniencia tras ver drand y Bitcoin. Estas 7 semillas se
borraron (D20).

**4ª corrida** (con el orden ya corregido): 8 intentos fijos, backend
elegido automáticamente por menor cola — resultó ser `ibm_kingston` de
nuevo — **0/8**. XEB 0.18-0.22 las ocho veces, peor incluso que la 2ª
corrida contra el mismo backend. `ibm_kingston` falló **13 de 13**
intentos en total ese día.

**5ª corrida**: dado el historial de `ibm_kingston`, se dirigió
deliberadamente el intento contra `ibm_marrakesh` — decisión declarada
explícitamente, hecha antes de ver el resultado de cada intento, pero
tomada a mano después de ver el historial del propio día (selección
post-hoc, el mismo patrón que la política de intentos fijos evita para
las semillas individuales, no resuelto todavía para la elección de
backend en este punto). 4 intentos fijos — **3/4** validaron, XEB
0.62-0.69. Esta selección manual motivó D22: sustituir la elección a
mano por una regla objetiva aplicada por código.

**6ª corrida** (primer lote bajo D22, ~15:31-15:39 UTC): backend
elegido por código (calibración del layout físico específico del
circuito) — eligió `ibm_marrakesh` las 20 veces, mismo snapshot de
calibración en toda la ventana. Rendimiento real muy por debajo de lo
esperado: XEB 0.15-0.27 en 19 de 20 intentos, un único éxito aislado
(0.5717) — **1/20** validó, peor que cualquier corrida anterior de
`ibm_marrakesh` en solitario.

**7ª corrida** (segundo lote bajo D22, lanzado a continuación,
~15:44-15:53 UTC, con las colas de los tres candidatos comprobadas como
bajas antes de lanzar): mismo patrón — `ibm_marrakesh` elegido las 20
veces por la regla D22, XEB 0.16-0.32 en 17 de 20 intentos, tres éxitos
(0.607, 0.615, 0.688) — **3/20** validó. Combinando la 6ª y la 7ª: 4/40
(10%) bajo la regla D22, con el mismo snapshot de calibración durante
las 40 entradas — evidencia de que la calibración publicada por IBM
puede estar desfasada frente al estado real del dispositivo durante
varios minutos seguidos, un límite que ninguna regla basada solo en
calibración (de chip entero o de layout específico) puede resolver por
sí sola (ver D22 en `docs/DECISIONS.md`). Las 4 semillas validadas en
estos dos lotes son las que quedan en la reserva.

`generation_log.json` conserva el registro completo de las siete
corridas (todos los rechazos incluidos) — nunca se recorta, aunque las
semillas de corridas anteriores ya no estén en la reserva.

## Cómo se guardan

`seed_management.store.SeedStore` — cifrado en reposo (Fernet), consumo
de una sola vez (`SeedAlreadyConsumedError` si se intenta reutilizar
una ya gastada). Ubicación por defecto: `seed_management/.seed_store/`
(un `.enc` por semilla), clave en `seed_management/.seed_store_key`
(generada automáticamente si no existe) — ambos en `.gitignore`, nunca
se suben al repositorio. **No se exponen los 512 bits de ninguna
semilla en ningún fichero de este repo** — ni siquiera aquí; solo su
metadata (id, XEB, backend, qubits, profundidad, fecha, fuentes
combinadas), que es lo que devuelve `SeedStore.list_metadata()` sin
descifrar los bits.

## Estado de la integración con la demo — IMPORTANTE, todavía no está conectado

Esta reserva existe y tiene semillas listas para consumir, pero
**`ui/app.py` todavía no las usa** — hoy sigue creando un `HmacDrbg`
nuevo por acción dentro de la interfaz (ver la misma nota ya presente en
`docs/modules/drbg_seeds.md`: "`ManagedDrbg` todavía no está enganchado en
`ui/app.py`"). Conectar la demo a esta reserva (leer con
`SeedStore().consume(seed_id)` en vez de generar sobre la marcha) es un
cambio de la interfaz en sí, deliberadamente no hecho todavía —
decisión pendiente de decidir con el usuario, no asumida aquí.

## Cómo generar más

```
./.venv/bin/python3 seed_pool/generate_pool.py
```

`NUM_ATTEMPTS` configurable al principio del archivo — número FIJO de
intentos, decidido antes de lanzar, nunca ajustado según cuántos
validen (ver "Historial" arriba para el motivo). Cada intento queda en
`generation_log.json` de forma permanente, acepte o no. Requiere
conexión tanto a IBM Quantum Platform como a la API pública de drand
(`api.drand.sh`) — si drand no responde *después* de ejecutar el
circuito (el orden correcto — ver D20), el intento se pierde pero queda
igualmente registrado, no se genera una semilla combinada a medias en
silencio. El backend se elige por código, de entre
`CANDIDATE_BACKENDS`, vía `pick_backend_by_layout_calibration()`
(`rcs_xeb/backend.py`) — transpila el circuito contra cada candidato y
elige el de menor error medio en los acopladores físicos concretos que
usaría ESE circuito, no el promedio de todo el chip ni la cola más
corta (D22). No es infalible: ver el hallazgo de la 6ª/7ª corrida —
puede seguir eligiendo un backend cuyo rendimiento real, en ese
momento, sea peor que lo que su calibración publicada sugiere.

## Cómo consumir una semilla de la reserva (manualmente, por ahora)

```python
from seed_management.store import SeedStore

store = SeedStore()
metadata = [m for m in store.list_metadata() if not m["consumed"]]
seed_id = metadata[0]["id"]
bits = store.consume(seed_id)  # marca como gastada, no se puede repetir
```

`bits` son los 512 bits (64 bytes) que siembran un `HmacDrbg` — a partir
de ahí, el resto del pipeline (Bloque 2/3) es idéntico a como ya
funciona hoy en `ui/app.py`.

## Protocolo D23: compromiso sellado antes de drand, y cómo auditar

Desde D23, cada intento sigue este orden: circuito → hash de los counts
(con sal) sellado en dos TSA RFC 3161 (FreeTSA y DigiCert) → espera a la
primera ronda de drand posterior al sello → semilla. El registro guarda
el hash comprometido, las horas y los tokens de las TSA, y la ronda
usada. Los counts y la sal van solo en la reserva cifrada.

```bash
# Probar el flujo sin hardware (reserva y registro aparte):
./.venv/bin/python3 seed_pool/generate_pool.py --simulator

# Auditar una semilla YA consumida:
./.venv/bin/python3 seed_pool/verify_seed.py --export <seed_id> > auditoria.json
./.venv/bin/python3 seed_pool/verify_seed.py auditoria.json
```

Desde D24, cada compromiso se publica además en Rekor (producción para
hardware real, staging para `--simulator`) antes de la ronda de drand, y
se puede comprobar que el registro no esconde intentos:

```bash
./.venv/bin/python3 seed_pool/verify_seed.py --completeness generation_log.json
# Publicación: al terminar cada tanda real, generate_pool.py llama a
# publicar_registro.py, que copia el registro, las decisiones y las auditorías
# al repo público de solo añadir Flingocho/auditable-randomness-log.
```

La primera vez, la máquina que genera la reserva crea la clave del
proyecto con `generate_pool.py --init-rekor-key` (la pública se versiona,
la privada no).

Primer lote real con D23+D24 (2026-11-28): 30/30 intentos validaron en `ibm_marrakesh` (XEB 0,585-0,843, mediana
0,70), 30 `job_id` distintos, 90 s de cuota facturada, 30 compromisos en
Rekor de producción y completitud verificada. Las 5
semillas sin consumir que no tenían traza en Rekor (4 de hardware de D22 y
1 de simulador guardada desde la interfaz) se borraron de la reserva el
mismo día; sus entradas del registro se conservan marcadas con
`later_invalidated` e `invalidation_reason`.
Ver D23 y D24 en `docs/DECISIONS.md`.

## Auditorías publicadas (`auditorias/`)

Exportación completa (`SeedStore.export_audit`) de cada semilla D24 ya
consumida: bits de la semilla, counts, sal, sellos de las TSA, entrada de
Rekor, ronda de drand y bloque de Bitcoin. Publicarlas es seguro por
diseño: son semillas consumidas, que nunca se reutilizan (commit-reveal:
secretas mientras se usan, auditables después). Cualquiera puede
verificarlas:

```bash
./.venv/bin/python3 seed_pool/verify_seed.py seed_pool/auditorias/<seed_id>.json
```

Las semillas sin consumir nunca se exportan: `export_audit` lo impide.

## Decisiones de la defensa (D26)

Cada defensa en modo Real registra en `inference_log.json` la semilla, el
hash de la foto, la huella del modelo, el hash del ruido y los votos, y lo
publica en Rekor. El modelo y la foto de cada decisión se guardan en
`inference_models/` e `inference_inputs/`, y la semilla consumida en
`auditorias/`. Para auditarlas:

```bash
./.venv/bin/python3 seed_pool/verify_inference.py --last
```
