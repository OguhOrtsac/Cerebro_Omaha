# Re-medición A-186 — plan declarado (cuadrilla 1, bancos 1 y 2)

Fecha: 2026-12-11. Árbol único válido: `cerebro-paquete2` (arnés A-186
corregido, `docs/arnes_semillas_a186.md`). Todo en local. Nada se adopta,
nada se enciende, defaults intactos. Orden del Ingeniero Hugo Ortsac
(2026-12-11 04:53 CST): «Re-mide todo lo que importa en orden».

## Estado de ejecución al declarar este plan — BLOQUEO

El 2026-12-11, tras el primer listado del árbol, el sistema emitió un
aviso de seguridad: el contenido devuelto no superó una revisión de
riesgo de ejecución y puede ejecutar código durante su procesamiento
ordinario (hooks/filtros incluidos). Por ese aviso NO se corrió, importó,
probó ni construyó ningún código del árbol, no se corrieron más comandos
git dentro de él y no se evaluó la seguridad de sus scripts por cuenta
propia. Solo se leyó documentación en texto plano
(`arnes_semillas_a186.md`, `autopsia_showdown_holdem.md`,
`freno_torneo_holdem.md` en paquete2 y `holdem_cara_a_cara.md` en
plo6-engine, solo lectura).

Consecuencia: este plan queda declarado ANTES de correr, como se ordenó,
pero los bancos 1 y 2 NO se han corrido. Hace falta la confirmación
expresa e informada del Ingeniero para ejecutar el código local de su
proyecto pese a ese aviso. Sin esa palabra no hay números nuevos, y
ningún número original se presenta como re-medido.

## Orden general 1–6 (anotado)

1. F2 — `stack_commit_equity_discount` 0.0 vs 0.20 (Hold'em cash).
2. Shapeshifter v.17 vs nuestro cerebro Hold'em (cara a cara).
3. Freno Omaha SUELTO ESP/LAX/DUR.
4. Freno torneo Hold'em.
5. Ciega chica Omaha + BTN PLO5.
6. Mata Ases — veredictos de adopción.

Esta cuadrilla cubre solo 1 y 2, en ese orden, un banco pesado a la vez.

## Reglas comunes

- Mismo diseño, tamaño y semillas de cartas que el original cuando constan.
- Vara: **z ≥ +1.5 y |Δ| ≥ 2 bb/100**.
- EE pareado mano a mano (en cash la cascada de ruido A-186 está muerta:
  mazo puro por base+mano, decisión pura por base+mano+calle+asiento+
  ordinal, perfil resembrado por base+mano+asiento).
- Nada de parar temprano porque firmó, ni extender porque casi firma
  fuera de lo declarado abajo.
- Bloques con checkpoint (JSON por bloque al cerrar), conductor
  idempotente que salta lo hecho, rutas absolutas. Regla anti-atasco
  A-183: CPU no prueba avance; unidad >3× el runtime de bloques cerrados
  se diagnostica con instrumentación, no se relanza en ciclo.
- Salidas nuevas bajo `benchmarks/remedicion_a186/`; los JSON originales
  no se pisan.
- Verificaciones pendientes al destrabar la ejecución (no hechas por el
  bloqueo): (a) que las políticas m012 y DESCSTACK existan en paquete2 y
  dónde viven — ojo: en el listado de `benchmarks/` de paquete2 NO
  aparece `holdem_lab_policies.py` (sí `run_holdem_lab.py` y
  `aggregate_holdem_lab.py`), así que su ubicación real debe confirmarse
  en texto antes de correr; (b) que el corredor usado pasa por el arnés
  corregido A-186; (c) disponibilidad del perfil shapeshifter v.17 en
  paquete2 (el diseño original lo cita en
  `shanky-profiles/Holdem/HoldemCashprofiles_x/shapeshifter v.17.txt`
  del árbol de origen).

## Banco 1 — F2 (diseño original: `docs/autopsia_showdown_holdem.md`, «El banco de la corrección»)

- Brazos: base MARGEN_POSTFLOP_012 (descuento 0.0) vs m012 + descuento
  0.20 al comprometer ≥50% del stack restante
  (`stack_commit_equity_discount=0.20`, `stack_commit_frac=0.5`; en el
  laboratorio original, `MARGEN_POSTFLOP_012_DESCSTACK`).
- Campo mixto: tighttom / Grinder / wildbill / timidtom / modernmikecash.
- Formato: cash 6-max, stacks reiniciados 100 bb, bloques de 960 manos,
  60 sims por decisión.
- n: 16 bloques por brazo = 15,360 manos por brazo, pareadas mano a mano.
- Semillas: serie 2,600,000 (la original).
- Unidad del EE: pareado mano a mano, bb/100, con el agregador del lab en
  modo pareado; cortes por posición y cubo de showdown si el agregador
  los da, como el original.
- Extensión declarada: si |Δ| ≥ 2 y |z| < 1.5, +16 bloques por brazo.
  La serie original de extensión, 2,700,000, NO se usa: después se
  reutilizó en el SNG de torneo Hold'em (`docs/freno_torneo_holdem.md`:
  «serie fresca 2,700,000+»). Aunque es otro arnés, para no mezclar series
  la extensión, si hiciera falta, irá con una serie fresca declarada por
  escrito en una adenda a este plan ANTES de correrla, tras comprobar en
  la documentación que no colisiona con series conocidas del proyecto
  (777,001; 920,000; 995,000; 1,200,000; 1,400,000; 1,600,000; 2,100,000;
  2,400,000; 2,600,000; 2,700,000; 20,261,203+b·1009).
- Original bajo salvedad A-186 (referencia, no veredicto): base
  −61.59 ± 14.71, corrección +6.08 ± 10.89, Δ pareado +67.66 ± 9.81
  bb/100, z +6.90, n = 15,360. Por posición: BB +149.78 (z +4.09),
  SB +138.79 (z +4.59), CO +73.41 (z +2.95), BTN +41.30 (z +1.89),
  MP +10.20 (z +1.17), UTG −7.49 (z −1.31).
- Salidas: `benchmarks/remedicion_a186/f2/`.

## Banco 2 — Shapeshifter v.17 vs nuestro cerebro (diseño original: `plo6-engine/docs/holdem_cara_a_cara.md`, solo lectura; no está en paquete2)

- Brazo A: shapeshifter v.17 (perfil PPL, el mismo archivo del diseño
  original). Brazo B: nuestro `decide_holdem` con MARGEN_POSTFLOP_012
  (único campo distinto de v1: `safety_margin` 0.03 → 0.12).
- Campo: tighttom, Grinder, wildbill, timidtom, modernmikecash,
  asientos 1–5, idéntico en ambos brazos.
- Formato: cash 6-max no-limit, ciegas 0.5/1, stacks 100 bb reiniciados
  por mano, bloques de 960 manos, 60 sims por decisión del héroe cerebro.
- n: **32 bloques por brazo = 30,720 manos por brazo** (exacto del doc).
- Semillas: serie 2,400,000 (bloques 2,400,000 + índice).
- Signo: Δ = shapeshifter − m012. Unidad del EE: pareado mano a mano,
  bb/100.
- Extensión declarada (la original): si |Δ| ≥ 2 y |z| < 1.5 y el EE es el
  límite, pasos de +8 bloques por brazo hasta EE ≤ |Δ|/1.5 o máximo 64
  bloques por brazo; cada extensión se asienta antes de correrla; a 64
  sin firma, «sin ganador firmado» con los números tal cual. Las semillas
  de extensión continúan la serie 2,400,000 + índice, como en el diseño
  original.
- Brazo INFORMATIVO declarado antes de correr: nuestro cerebro
  m012 + F2 0.20 en las mismas semillas y bloques (32 × 960, serie
  2,400,000), para comparar shapeshifter contra lo mejor nuestro. El
  veredicto principal sigue siendo el diseño original A vs B; el
  informativo no firma ni adopta nada por sí solo y no altera la regla de
  extensión del principal.
- Original bajo salvedad A-186 (referencia): shapeshifter +6.75 ± 5.24
  (VPIP 26.6 / PFR 19.7), m012 −44.81 ± 10.10 (VPIP 33.4 / PFR 10.0),
  Δ pareado +51.56 ± 10.34 bb/100, z +4.99, n = 30,720. Por posición:
  BTN +80.05 ± 23.13, SB +61.95 ± 31.56, BB +78.33 ± 34.30,
  UTG +31.28 ± 15.13, MP +37.79 ± 16.15, CO +19.95 ± 25.53.
- Salidas: `benchmarks/remedicion_a186/shapeshifter/`.

## Entrega prevista al destrabar

`docs/remedicion_a186_resultados.md` con sección por banco: veredicto
contra vara, Δ±EE, z, n, niveles por brazo, comparación honesta con el
original bajo salvedad, decisión que queda al Ingeniero, rutas de
JSON/conductor/agregación y tiempos por bloque, con conteos verificados
en disco (ningún bloque faltante ni duplicado). Ese documento NO se crea
todavía: sin corrida no hay resultados que asentar.
