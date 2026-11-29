# docs/FLUJO.md

Flujo completo del sistema, de punta a punta: cómo se genera cada semilla,
cómo la usa la demo y cómo la audita un tercero. Cada paso lleva la
decisión que lo justifica (ver `docs/DECISIONS.md`). Estado a 2026-11-28
(D18-D26). Si cambia el flujo de la demo, actualizad este diagrama.

```mermaid
flowchart TD
  subgraph G["1 · Generación de semillas · seed_pool/generate_pool.py · antes de la demo"]
    direction TB
    G0["Nº de intentos fijado de antemano<br/>(D18: no se reintenta hasta que salga bien)"]
    G1["Último bloque de Bitcoin<br/>→ semilla del circuito (SHA-256)"]
    G2["Circuito RCS: 8 qubits, profundidad 16<br/>rotaciones de ángulo continuo + CNOT en cadena (D10)"]
    G3["Elegir backend por la calibración de los<br/>acopladores que usa ESE circuito (D22)"]
    G4["Ejecutar en IBM Heron · 2000 tiradas<br/>guardar job_id + hora de envío (D18)"]
    G5{"XEB frente a la distribución ideal<br/>¿entre 0,5 y 1,5?"}
    GR["Rechazado<br/>se registra igual (D18)"]
    G6["Compromiso: SHA-256(counts + job + sal)<br/>la sal oculta los counts (D23)"]
    G7["Sellar en 2 TSA RFC 3161: FreeTSA + DigiCert<br/>cada una verificada con su raíz (D23, D25)"]
    G8["Firmar con la clave del proyecto y publicar<br/>en Rekor de producción, solo añadir (D24)"]
    G9["Esperar la 1.ª ronda de drand posterior<br/>al sello más tardío + 2 s (D23)"]
    G10["Semilla = SHA-512(counts ‖ drand ‖ Bitcoin)<br/>fuentes con supuestos independientes (D19)"]
    G11[("Reserva cifrada (Fernet)<br/>semilla + registro de auditoría")]
    GL[("generation_log.json<br/>solo se añade, nunca se borra")]
    G0 --> G1 --> G2 --> G3 --> G4 --> G5
    G5 -- no --> GR --> GL
    G5 -- sí --> G6 --> G7 --> G8 --> G9 --> G10 --> G11
    G10 --> GL
  end

  subgraph U["2 · Demo en vivo · pestaña Demo (ui/demo_tab.py) y Bloque 3"]
    direction TB
    U0["Foto de una identidad"] --> U1["Ataque PGD dirigido, ε = 0,02<br/>versión digital de las gafas"]
    U1 --> U2{"Modo"}
    U2 -- Ensayo --> UE["Semilla nueva en simulador<br/>no se guarda ni gasta reserva"]
    U2 -- Real --> U3["Siguiente semilla en orden fijo (D26)<br/>consumo de un solo uso"]
    U3 --> U4["HMAC-DRBG, NIST SP 800-90A<br/>expande la semilla"]
    UE --> U4
    U4 --> U5["Box-Muller → ruido gaussiano, σ = 0,045<br/>huella del ruido exacto (D26)"]
    UM["Modelo: FaceNet vggface2 congelado<br/>+ cabeza lineal, semilla fija (D26)"] --> U6
    U5 --> U6["Randomized smoothing (Cohen et al.)<br/>200 copias ruidosas y voto"]
    U6 --> U7["Identidad decidida"]
    U6 -- "solo modo Real" --> U8["Registro de la decisión: semilla, hash de la foto,<br/>huella del modelo, hash del ruido, votos (D26)"]
    U8 --> U9["Firmar y publicar en Rekor<br/>en el momento de decidir"]
    U3 --> U10["Publicar la auditoría de la semilla consumida<br/>seed_pool/auditorias/ · commit-reveal"]
  end

  subgraph A["3 · Auditoría por un tercero · sin fiarse del equipo"]
    direction TB
    A1["verify_seed.py<br/>compromiso · sellos por raíz · Rekor · orden drand<br/>drand · Bitcoin · semilla · XEB · hora de envío"]
    A2["verify_seed.py --completeness<br/>toda entrada de la clave en Rekor está declarada (D24)"]
    A3["verify_inference.py<br/>registro · Rekor al decidir · orden fijo · modelo · foto<br/>regenera el ruido y recalcula la decisión (D26)"]
    A4["Con la cuenta de IBM:<br/>hora, backend y counts del job (D25)"]
    A5["Fuera de alcance:<br/>origen cuántico a 8 qubits (falsificable)<br/>filtración por quien tiene la clave"]
  end

  G11 --> U3
  U10 --> A1
  GL --> A2
  G8 --> A2
  U9 --> A3
  A1 --> A4
  A3 -.- A5

  classDef gen fill:#e8f0fb,stroke:#2a78d6,color:#0b0b0b
  classDef use fill:#fdeee6,stroke:#eb6834,color:#0b0b0b
  classDef aud fill:#e6f6ef,stroke:#1baf7a,color:#0b0b0b
  classDef lim fill:#f2f1ed,stroke:#55534e,color:#0b0b0b,stroke-dasharray:4 3
  class G0,G1,G2,G3,G4,G5,GR,G6,G7,G8,G9,G10,G11,GL gen
  class U0,U1,U2,UE,U3,U4,U5,UM,U6,U7,U8,U9,U10 use
  class A1,A2,A3,A4 aud
  class A5 lim
```

## Qué protege cada estrategia

| Estrategia | Frente a qué |
|---|---|
| Intentos fijos y registro de solo añadir (D18) | Repetir hasta que salga una semilla conveniente |
| Circuito elegido por Bitcoin | Elegir a dedo un circuito fácil o preparado |
| Backend por calibración (D22) | Elegir el backend a mano después de ver resultados |
| Compromiso con sal y dos TSA (D23, D25) | Cambiar los counts después de ver drand; depender de una sola TSA |
| Rekor y completitud (D24) | Descartar en secreto un intento que no conviene |
| drand posterior al sello (D19, D23) | Que el operador elija la semilla aunque falsifique los counts |
| Orden fijo de consumo (D26) | Escoger la semilla que deja pasar un ataque concreto |
| Registro de cada decisión (D26) | Usar otro ruido, otro modelo o cambiar el resultado |
| **Fuera de alcance** | Filtración de una semilla por quien tiene la clave de la reserva; falsificar la parte cuántica a 8 qubits (ver `spoofing_cost/`) |
