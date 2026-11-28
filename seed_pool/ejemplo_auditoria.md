# Ejemplo de auditoría (D23 + D24)

Salida real de `seed_pool/verify_seed.py` sobre semillas generadas el
2026-11-28 en **modo simulador** (`generate_pool.py --simulator`:
AerSimulator ideal, sellos reales de FreeTSA y DigiCert, publicación real
en **Rekor staging** y rondas reales de drand). Sirve como material para
enseñar en el pitch lo que la demo en vivo no muestra: las semillas de
hardware real que hay hoy en la reserva son anteriores a D23/D24.

Dilo así: "esto es una semilla de simulador; el protocolo es el mismo que
se usará con hardware real". No la presentes como semilla de hardware.

## 1. Auditoría de una semilla ya consumida

```
$ verify_seed.py --export a68ca4e2-… > auditoria.json   # solo si está consumida
$ verify_seed.py auditoria.json
Auditoría de la semilla a68ca4e2-62b3-4f47-a73d-5de0359ad55b

  [OK  ] compromiso: SHA-256 recalculado 26d94bb770c0df42… vs sellado 26d94bb770c0df42…
  [OK  ] dos TSA distintas: TSA presentes: ['digicert', 'freetsa']
  [OK  ] sello freetsa: firma válida, hora 2026-11-28T14:12:46+00:00
  [OK  ] sello digicert: firma válida, hora 2026-11-28T14:12:46+00:00
  [OK  ] publicado en Rekor: staging, índice 57110376, hora firmada 2026-11-28T14:12:47+00:00
  [OK  ] entrada presente en el log de Rekor: consultada en staging
  [OK  ] ronda de drand posterior al sello: según la regla toca la ronda 6681472; el registro usa la 6681472
  [OK  ] aleatoriedad de drand: ronda 6681472 publicada por drand
  [OK  ] semilla del circuito desde Bitcoin: derivada 3488230099 vs registrada 3488230099
  [OK  ] bloque de Bitcoin: bloque #977947 en Blockstream
  [OK  ] semilla = SHA-512(counts ‖ drand ‖ Bitcoin): recalculada a partir de los datos públicos y los counts revelados
  [OK  ] XEB recalculado: 0.8971 vs registrado 0.8971
  [  -  ] origen cuántico de los counts: no verificable a 8-12 qubits (se pueden fabricar por simulación clásica)
  [  -  ] job de IBM: job_id 5fa42b0f-0aa5-4dfb-add5-5fe4be3dd200: solo verificable por IBM o la cuenta que lo envió

Resultado: SUPERA la auditoría
(Las líneas con '-' no se pueden comprobar desde fuera; ver la explicación de cada una.)
```

Qué enseñar: las líneas con OK son lo que cualquiera puede recalcular
sin fiarse del equipo. Las dos líneas con "-" son lo que no se puede
comprobar desde fuera, y el propio informe lo dice.

## 2. Completitud: ¿esconde el registro algún intento?

Registro completo:

```
$ verify_seed.py --simulator --completeness generation_log_simulator.json
Completitud del registro generation_log_simulator.json frente a Rekor (staging)

  [OK  ] todo compromiso publicado está declarado: 3 compromisos en Rekor (staging), 6 en el registro
  [  -  ] alcance del índice de Rekor: la búsqueda por clave no tiene garantía criptográfica de completitud; la garantía fuerte exige monitorizar el log entero

Resultado: COMPLETO
```

El mismo registro con un intento quitado a mano (simula un operador que
descarta en secreto una semilla que no le conviene tras ver drand):

```
Completitud del registro registro_con_un_intento_quitado.json frente a Rekor (staging)

  [FALLA] todo compromiso publicado está declarado: 3 compromisos en Rekor (staging), 5 en el registro; sin declarar: ['71d46696179fcd5d…']
  [  -  ] alcance del índice de Rekor: la búsqueda por clave no tiene garantía criptográfica de completitud; la garantía fuerte exige monitorizar el log entero

Resultado: NO completo: hay intentos sin declarar
```

(Los "6 en el registro" del caso completo incluyen 3 intentos de una
corrida anterior a D24, que no se publicaron en Rekor.)
