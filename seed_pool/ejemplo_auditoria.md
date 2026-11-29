# Ejemplo de auditoría (D23 + D24)

Salidas reales de `seed_pool/verify_seed.py`, para enseñar en el pitch o
tener de respaldo si la auditoría en directo no se puede hacer (sin red o
sin tiempo).

## 1. Auditoría de una semilla de hardware real

Semilla `2d1d09eb…`, del primer lote real con el protocolo completo
(2026-11-28, `ibm_marrakesh`), consumida a propósito para probar la ruta
de producción. Todas las consultas en línea: TSA, Rekor de **producción**,
drand y Blockstream.

```
$ verify_seed.py --export 2d1d09eb-… > auditoria.json   # solo si está consumida
$ verify_seed.py auditoria.json
Auditoría de la semilla 2d1d09eb-423e-4ea8-bdfe-249c20aecb10

  [OK  ] compromiso: SHA-256 recalculado 3ff479160a057e1f… vs sellado 3ff479160a057e1f…
  [OK  ] dos TSA distintas: TSA presentes: ['digicert', 'freetsa'] (se exige cada una de ['digicert', 'freetsa'] una vez, con sellos distintos, y cada sello se verifica solo contra la raíz de su TSA)
  [OK  ] sello freetsa: firma válida, hora 2026-11-28T16:45:58+00:00
  [OK  ] sello digicert: firma válida, hora 2026-11-28T16:45:58+00:00
  [OK  ] publicado en Rekor: production, índice 4164592222, hora firmada 2026-11-28T16:45:59+00:00
  [OK  ] entrada presente en el log de Rekor: consultada en production
  [OK  ] ronda de drand posterior al sello: según la regla toca la ronda 6681779; el registro usa la 6681779
  [OK  ] aleatoriedad de drand: ronda 6681779 publicada por drand
  [OK  ] semilla del circuito desde Bitcoin: derivada 1460854955 vs registrada 1460854955
  [OK  ] bloque de Bitcoin: bloque #977953 en Blockstream
  [OK  ] semilla = SHA-512(counts ‖ drand ‖ Bitcoin): recalculada a partir de los datos públicos y los counts revelados
  [OK  ] XEB recalculado: 0.8427 vs registrado 0.8427
  [  -  ] origen cuántico de los counts: no verificable a 8-12 qubits (se pueden fabricar por simulación clásica)
  [OK  ] hora de envío coherente con el sello: enviado 2026-11-28T16:45:50.366769+00:00 · primer sello 2026-11-28T16:45:58+00:00
  [OK  ] job de IBM: hora de envío: IBM registra la creación a las 2026-11-28T17:45:50.162435+01:00 (0.2 s de diferencia)
  [OK  ] job de IBM: backend: IBM: ibm_marrakesh · registro: ibm_marrakesh
  [OK  ] job de IBM: counts: 2000 tiradas comparadas con los counts comprometidos

Resultado: SUPERA la auditoría
(Las líneas con '-' no se pueden comprobar desde fuera; ver la explicación de cada una.)
```

Qué enseñar: las líneas con OK son lo que cualquiera puede recalcular sin
fiarse del equipo; las tres de "job de IBM" solo salen en verde cuando la
auditoría se ejecuta con la cuenta que envió el job (sin ella, salen con
"-" y el informe explica por qué). La del origen cuántico no se puede
comprobar a esta escala, y el propio informe lo dice.

### 1b. Lo que solo puede comprobar quien tiene la cuenta de IBM (o IBM)

Consultando ese `job_id` con la cuenta que lo envió:

```
job dc5gafls2omc738gnrvg | backend: ibm_marrakesh | estado: DONE | creado: 2026-11-28 17:45:50+01:00
counts de IBM == counts comprometidos: True (2000 tiradas, 254 bitstrings distintos)
```

Es lo que el jurado de IBM puede verificar por su cuenta: que los counts
de la semilla son exactamente los de un job real en su hardware. Sigue
sin demostrar que el operador no pudiera fabricarlos (ver "A quién
protege la parte cuántica" en `docs/project.md`), pero sí que no los
fabricó en este caso.

## 2. Completitud: ¿esconde el registro algún intento?

Registro real frente a Rekor de producción:

```
$ verify_seed.py --completeness generation_log.json
Completitud del registro seed_pool/generation_log.json frente a Rekor (production)

  [OK  ] todo compromiso publicado está declarado: 30 compromisos en Rekor (production), 30 en el registro
  [  -  ] alcance del índice de Rekor: la búsqueda por clave no tiene garantía criptográfica de completitud; la garantía fuerte exige monitorizar el log entero

Resultado: COMPLETO
```

Y qué pasa si se esconde un intento. Esta prueba es de **simulador**
(registro del modo `--simulator` contra Rekor staging, con un intento
quitado a mano para simular un operador que descarta en secreto una
semilla que no le conviene tras ver drand):

```
Completitud del registro registro_con_un_intento_quitado.json frente a Rekor (staging)

  [FALLA] todo compromiso publicado está declarado: 3 compromisos en Rekor (staging), 5 en el registro; sin declarar: ['71d46696179fcd5d…']
  [  -  ] alcance del índice de Rekor: la búsqueda por clave no tiene garantía criptográfica de completitud; la garantía fuerte exige monitorizar el log entero

Resultado: NO completo: hay intentos sin declarar
```
