# Banco de la PUERTA DE SHOWDOWN en doble board — resultado

**Fecha:** 2026-12-14. **Origen:** candidata 2 de la auditoría de
fugas 2026-12-13 (`plo6-engine/docs/auditoria_fugas_2026-12-13.md`):
en manos reales mostradas en PLO6_DB, 101 mostradas, −931 fichas,
z −2.81; 76 (75%) cobraron NADA, 18 la mitad, 7 scoop.
**Orden:** el Ingeniero Hugo Ortsac, 2026-12-14 («marchas
forzadas»). Todo en local; nada adoptado ni encendido.

## La pieza medida

Perillas nuevas en `Policy` (`brain.py`), default OFF = identidad
(probada en `tests/test_puerta_db_showdown.py`: 6 tests, con la
batería del freno DB y la regresión A-186: 30 passed):

- `db_showdown_gate: bool = False`
- `db_showdown_gate_weak_floor_mult: float = 1.0`

Con la puerta armada: SOLO doble board, SOLO turn/river y SOLO
enfrentando apuesta — si la equity del board débil (la menor de
`equity_board1/2`) cae bajo el piso = mult × cuota justa
(1/(rivales+1)), la decisión es FOLD. Ayuda, por diseño, SOLO a
doble board; no toca board simple, preflop ni flop.

## Diseño del banco (declarado antes de correr)

- Configuración A del banco del freno DB: asiento 0 héroe con la
  marcha `C2_SUELTO`, asientos 1–5 = 5 copias del perfil PPL de
  la celda (8 perfiles). Limitación heredada y declarada: los
  perfiles PPL evalúan solo el board 1 en doble board.
- Brazos: `PDB-BASE` (puerta apagada) y `PDB-GATE` (puerta
  armada, mult 1.0). Pareado por cartas con el arnés A-186.
- Serie fresca propia **3,600,000** (verificada sin colisión; la
  3,500,000 la usa el banco de llamadas delgadas; no se tocó
  ningún archivo del banco del freno DB, serie 3,100,000).
- Externo: 4 bloques × 480 manos × 8 perfiles = **32 bloques y
  15,360 manos por brazo** (sobre el mínimo de la auditoría: 16
  bloques por brazo). Ajuste declarado por CPU: el bloque piloto
  tomó ~15 min de reloj con la máquina compartida entre cuatro
  bancos; el diseño de 12 bloques/perfil del freno DB no cabía
  en la jornada sin romper el pareo.
- Espejo interno (secundario, comportamiento): héroe contra 5
  copias del propio cerebro en la misma marcha, serie 3,650,000,
  6 bloques × 240 manos = 1,440 manos por brazo.
- Conductor idempotente con checkpoints bajo el árbol del
  proyecto (`benchmarks/drive_puerta_db.py`, trabajos en
  `puerta_db_jobs.json`, salidas en `benchmarks/puerta_db_runs/`,
  bitácoras en `benchmarks/bench_logs/puerta_db/`). Cierre:
  **76/76 unidades, 0 fallos** (el conductor murió en un
  reemplazo de VM con las 76 salidas ya escritas; el conteo en
  disco es el cierre verificado).
- Vara: z ≥ +1.5 y |Δ| ≥ 2 bb/100 en el Δ pareado pooled.

## Resultado externo (el que firma)

| Brazo | Nivel (bb/100) | n |
|---|---:|---:|
| PDB-BASE | −7.02 ± 12.73 | 15,360 |
| PDB-GATE | −24.55 ± 12.58 | 15,360 |

**Δ pareado GATE − BASE = −17.53 ± 3.26 bb/100, z = −5.37**
(n = 15,360 manos pareadas). Por perfil: negativo en 7 de 8
(Cash −36.9, Raise_Pot_Cash −29.8, FastFred −25.6, NIT −16.9,
MTT-SNG −16.0, SAT −13.0, Raise_Pot_VPIP −2.8; solo VPIP +0.9,
sin firma). La puerta disparó **1,842 veces** en el brazo GATE.

### Corte de showdown por brazo (registro por mano del corredor)

| Corte | BASE | GATE |
|---|---:|---:|
| Manos totales | 15,360 | 15,360 |
| Héroe mostró | 2,079 (13.54%) | 1,616 (10.52%) |
| — cobró NADA | 823 (39.59% de mostradas) | 732 (45.30%) |
| — cobró parcial | 1,114 (53.58%) | 789 (48.82%) |
| — de ellas, mitad exacta | 1,000 | 691 |
| — scoop | 142 (6.83%) | 95 (5.88%) |
| Neto de las mostradas | +3,138.5 bb | +3,709.7 bb |
| bb/100 sobre mostradas | +151.0 | +229.6 |

Lectura honesta del corte: la puerta SÍ mejora la calidad media
de los showdowns que deja pasar (+229.6 vs +151.0 bb/100 por mano
mostrada) y reduce las mostradas en ~22%, pero el % que cobra
nada entre las que quedan NO baja (45.3% vs 39.6% — poblaciones
distintas: la puerta también foldea manos que habrían cobrado la
mitad). El costo de foldear en turn/river manos con un board
débil pero con equity real (medio bote, proyectos) supera con
mucho el ahorro: **el neto total empeora en −17.5 bb/100**.

## Resultado espejo interno (secundario)

Δ pareado = **+3.34 ± 11.94 bb/100, z +0.28** (n = 1,440): sin
firma en ninguna dirección; la puerta disparó 102 veces. Contra
el propio cerebro el efecto no se separa de cero — el daño del
banco externo viene del campo PPL, no del espejo.

## Veredicto

**NO FIRMA a favor; firma EN CONTRA (z = −5.37, más allá de la
vara en dirección negativa).** La puerta de showdown DB, tal como
fue diseñada (piso = cuota justa sobre la equity del board
débil, turn/river), **queda APAGADA y no se adopta**. El hallazgo
de la auditoría era real en manos reales (75% cobraba nada),
pero esta corrección concreta destruye más valor del que
protege: la equity del board débil por Monte Carlo ya trae el
potencial de mejora, y foldear todo lo que cae bajo la cuota
justa tira medios botes y proyectos que sí pagan.

Nada se adoptó ni se encendió: `db_showdown_gate` queda en
`False` por defecto en el paquete, con sus tests. El resumen
numérico completo está en
`benchmarks/puerta_db_runs/resumen.json`.
