# Corrección del cerebro común — equity contra el rango que apuesta (board sencillo)

**Fecha:** 2026-12-18. **Árbol:** `cerebro-paquete2`, rama
`paquete-mejoras-2026-12-08`. **Estado:** candidata implementada
y piloteada; perilla en OFF (0.0); banco completo PREPARADO,
NO lanzado; nada adoptado, nada desplegado.

**Motivo.** La fuga dominante medida del sistema está en los
calls finales: diagnóstico de equipo 2026-12-17
(`docs/diagnostico_equipo_fugas_2026-12-17.md`) — en cash de
equipo, calls finales de river −116,227 bb (z −26.8) y de turn
−89,086 bb (z −18.6); calls de turn en cualquier punto
−196,805 bb (z −26.4); la partición de la pérdida por calle de
cierre es river 83%. El banco individual cerrado el 2026-12-18
confirmó que ninguna marcha se salva sola (C2_BASE −30.99,
C2_SUELTO −25.49, C2_MUY_SUELTO −48.60 bb/100, las tres con
firma contra cero): la corrección es el cerebro común.

**Hipótesis raíz** (banco Shanky 2026-11-05 y auditorías): el
cerebro valora su equity contra manos ALEATORIAS, no contra el
rango que realmente apuesta o sube contra nosotros; los calls
marginales se ven mejores de lo que son y se pagan de más,
sobre todo cerrando la acción en turn y river.

**Lo que NO es esta candidata:** otra puerta de margen
genérica. Los pisos de margen ya se midieron (B1 dentro de
equipo: no firmó; puertas de call en torneo: firmaron EN
CONTRA dos veces; margen de river DB: no firmó). Esta candidata
cambia la EQUITY DE ENTRADA de la comparación — el estimador,
no el umbral.

---

## (a) Dónde vive hoy el cálculo (board sencillo, PLO5)

Todo en `src/plo6_engine/brain.py`, función `decide`:

1. **Simulación principal** (líneas ~1855–1870):
   `simulate_equity([hand], board=boards[0],
   unknown_opponents=state.num_opponents, seed=seed)` — los
   rivales desconocidos son manos **uniformemente aleatorias**
   del mazo restante. En board sencillo,
   `adjusted = hero.equity` (sin ajuste: la penalización/
   bono son de doble board).
2. **Equity de continuación** (línea ~2823):
   `continue_equity = adjusted * (1.0 - range_discount)`,
   donde `range_discount` solo se activa si
   `raises_faced_street >= 1` y vale
   `Policy.range_discount_postflop` — que es **0.0 en las tres
   marchas C2** (`cerebro2_variantes.py`, `_BASE_FIELDS`) y en
   los perfiles vivos. Es decir: hoy, en board sencillo, la
   equity que sostiene un CALL postflop es la equity contra
   manos aleatorias, sin ningún ajuste por el rango del que
   apuesta, en ninguna calle.
3. **Comparación** (línea ~3824): `continue_ok =
   continue_equity >= continue_threshold_eff` con
   `continue_threshold = pot_odds + margin` (margin =
   safety_margin + desplazamientos). Si la continuación no
   pasa y la puerta de equipo tampoco, la mano foldea
   (línea ~4198) ANTES de considerar la subida: la puerta de
   continuación es la primera puerta con apuesta enfrente.
   La puerta de raise y la de apuesta por valor consumen
   `adjusted` (la uniforme), no `continue_equity`.
4. **El condicionamiento por rangos existe, pero solo en
   doble board:** §13 (`db_range_alpha`, líneas ~1924–1955)
   corre la misma simulación con `bettor_weight_fn` y
   sustituye la base de la continuación; §16
   (`db_read_classes`) hace lo propio con clases nombradas.
   Ambas guardas exigen `double_board`. En PLO5 board
   sencillo — la variante de la fuga — nunca corren.
5. **La plomería ya llega:** `table.py` (líneas ~690–744)
   plomea `bettor_aggressive_actions` en TODO estado con
   apuesta enfrente (el conteo de acciones agresivas en la
   mano del último agresor, excluyendo socios), en board
   sencillo y doble. El simulador
   (`simulator.simulate_equity`) ya acepta
   `bettor_weight_fn` en la ruta de board sencillo y devuelve
   `range_weighted` + `range_ess`: pesa cada rollout por la
   fuerza hecha de la mano muestreada del rival desconocido
   nº 0 sobre el board conocido (los repartos rivales son
   iid: designar a uno como «el apostador» es exacto; los
   demás quedan uniformes).

**Resumen:** la pieza que falta no es infraestructura — es
encender en board sencillo, y solo en turn/river, el estimador
que doble board ya tiene.

## (b) La corrección: `Policy.sb_range_alpha`

Perilla nueva en `Policy` (`brain.py`), default **0.0 =
apagada = identidad bit a bit** (con α = 0 no se pide ninguna
simulación extra). Declarada ANTES de correr el piloto:

- **Disparo (todas las condiciones):** board sencillo (no
  doble board), calle **turn o river**, `to_call > 0`,
  `sb_range_alpha > 0`, `bettor_aggressive_actions` plomeado
  y ≥ 1, `num_opponents ≥ 1`, y no estar en el estado «solos»
  (ahí el apostador es un socio: su rango no se condiciona —
  la misma guarda de §13). **Preflop congelado y flop fuera**
  por construcción.
- **Mecanismo (el de §13, sin piezas nuevas):** se corre la
  MISMA simulación (misma semilla y mismas sims: rollouts
  idénticos) con
  `bettor_weight_fn = _bettor_weight_fn(α, A)`: peso del
  rollout `w = (0.10 + 0.90·s)^(α·A)`, con s = fuerza HECHA
  de la mano muestreada del apostador sobre el board conocido
  (clase treys mapeada a [0,1]) y A = sus acciones agresivas
  en la mano. Si el tamaño efectivo de muestra de los pesos
  (ESS) es ≥ 8, la equity ponderada del héroe sustituye a la
  uniforme como base de la continuación, con el mismo
  `range_discount` encima:
  `continue_equity = equity_ponderada · (1 − range_discount)`.
  Con ESS < 8 manda la uniforme (declarado en la
  explicación).
- **Qué no toca:** puertas de raise y de apuesta (siguen con
  la equity ajustada uniforme); tamaños; preflop; flop; doble
  board (§13/§16 mandan ahí). La puerta de equipo
  (`team_call_carry`) hereda la continuación, como en §13.
- **Diferencia declarada frente a los pisos de margen:** al
  cambiar la equity y no el umbral, una subida marginal cuya
  continuación condicionada no pasa cae a FOLD por la puerta
  de continuación (los pisos se topaban en la puerta de raise
  para no degradar RAISE→FOLD; aquí la degradación es la
  composición de §13 y queda declarada y medida en las
  pruebas y en el piloto).
- **α del brazo ON = 1.0**, fijado antes del piloto.
  Justificación: en la puerta de spots de §13 (doble board,
  120 spots a 4,000 sims; `docs/plo6_doble.md` §13.5 en
  plo6-engine) α=1.0 fue la concentración más suave medida:
  convirtió 28% de los calls perdedores rompiendo 7.5% de
  los defendibles (α=2: 56%/16.4%; α=3: 69%/29.9%), y el
  error del estimador contra la equity real cayó en todo α
  (MAE 0.0897 vs 0.1122 de la uniforme a α=1). El modo de
  fallo de α alto en §13 era el máx() de fuerza entre dos
  boards, que en board sencillo no existe (una sola fuerza).
  A las 60 sims del banco, α=1.0 protege el ESS (piloto:
  ESS 37 en el spot de river a 60 sims). **Declarado:** la
  medición de §13 es de OTRA variante; no se transfiere
  sola — decide el banco B5.
- **Limitaciones declaradas** (las de §13.3 que aplican): el
  tamaño de la apuesta actual no entra (solo el conteo de
  agresión acumulada); la fuerza es de mano HECHA — los
  proyectos puntúan bajo (en river la clase es exacta; en
  turn, informativa); la fuerza se evalúa sobre el board
  actual para todas sus acciones; los demás rivales vivos
  quedan uniformes; sin lectura de identidad/estilo del
  apostador.
- **Exposición:** la explicación de `decide` trae
  `sb_range_alpha`, `sb_range_bettor_actions`,
  `sb_range_conditioned_equity` (ponderada cruda),
  `sb_range_continue_equity`, `sb_range_ess`,
  `sb_range_applied`, y la razón lo narra cuando aplica.

**Pruebas** (`tests/test_sb_range_alpha.py`, 10/10): default
0.0 en Policy, perfiles vivos y las tres marchas; identidad
en cero (acción, monto y margen idénticos en turn, river,
flop, preflop y doble board, sin simulación extra pedida);
conversión CALL→FOLD en turn (uniforme 0.526 vs puerta 0.393;
condicionada 0.387) y RAISE→FOLD en river (uniforme 0.566,
condicionada 0.171) con α=1.0 a 2,000 sims, semilla 777;
flop no aplica; sin conteo (None o 0) no aplica; guarda ESS
(10 sims, α=3.0 → ESS 3.42 < 8, manda la uniforme); a 60
sims la candidata sí aplica (ESS ≥ 8). **Batería
relacionada:** 91 passed + 8 subtests, 0 fallos (sb_range +
inversión alta + pisos de turn/continuación + sizing +
equipo trío + freno + river DB + puertas DB + interruptor de
compañeros + continuación preflop + autopsia C2). **Humos:**
13/13 PASS con el `.venv` de plo6-engine.

## (c) Piloto pareado (funcionamiento — Δ declarado RUIDO)

`benchmarks/piloto_sb_range_2026-12-18.py`; resultados en
`benchmarks/sb_range_piloto_2026-12-18.json`. Trío
C2_BASE×3 (índice 46) y C2_BASE solo, contra Cash_plo5,
Raise_Pot_Cash_plo5 y NIT_plo5; 240 manos por bloque y brazo,
60 sims, semillas 6,800,000 + índice×100 pareadas entre
brazos (arnés A-186). Cambios contados EXACTO por spot: cada
decisión héroe donde la candidata aplicó se re-decidió en el
acto con α=0.0, mismo estado y misma semilla pura (técnica
del conteo en sombra); en el trío se excluye la decisión en
sombra de la capa de equipo.

**Trío BAS×3** (720 manos/brazo):

| Perfil | Aplicó (turn/river) | Cambió | Transiciones | Δ neto (bb) |
|---|---|---|---|---|
| Cash | 59 (45/14) | 14 | 12 turn C→F, 1 river C→F, 1 river R→F | +231.69 |
| Raise_Pot_Cash | 50 (29/21) | 7 | 3 turn C→F, 1 turn R→F, 3 river C→F | +78.98 |
| NIT | 66 (53/13) | 8 | 5 turn C→F, 1 turn R→F, 1 river C→F, 1 river R→F | −113.16 |
| **Total** | **175** | **29** | todas hacia FOLD | **+197.51** |

**C2_BASE solo** (720 manos/brazo):

| Perfil | Aplicó (turn/river) | Cambió | Transiciones | Δ neto (bb) |
|---|---|---|---|---|
| Cash | 31 (21/10) | 5 | 4 turn C→F, 1 river C→F | −102.07 |
| Raise_Pot_Cash | 21 (13/8) | 4 | 4 turn C→F | +93.65 |
| NIT | 39 (26/13) | 5 | 4 turn C→F, 1 river C→F | +55.89 |
| **Total** | **91** | **14** | todas hacia FOLD | **+47.47** |

Lectura honesta del piloto:

- La palanca **muerde donde debe**: aplica solo en turn y
  river (266 aplicaciones), cambia 43 decisiones y TODAS son
  CALL→FOLD o RAISE→FOLD — jamás abre un call nuevo, jamás
  toca flop ni preflop. La tasa de cambio sobre aplicaciones
  es 16% (trío) y 15% (solo).
- El Δ neto (+27.4 bb/100 en trío, +6.6 en solo) es **RUIDO
  DECLARADO, no evidencia**: a 240 manos por bloque el error
  típico es ±50–100 bb/100 y el signo cambia por perfil
  (NIT en trío: −113 bb; Cash en solo: −102 bb). El piloto
  prueba funcionamiento; el veredicto es del banco completo.
- Costo: el brazo ON corre una simulación extra por spot
  donde aplica (turn/river con apuesta y conteo): el piloto
  trío tardó ~15 min para 6 bloques de 240 manos entre
  ambos brazos y el conteo contrafactual.

## (d) Banco completo — PREPARADO, NO LANZADO

**Banco B5-EQUITY-RANGO-SB.** Manifiesto:
`benchmarks/equipo_rango_jobs.json`. Conductor idempotente:
`benchmarks/drive_rango.py` (bajo el árbol del proyecto).
Lanzamiento: `benchmarks/equipo_rango_runs/LANZAMIENTO.md`
(comando exacto de unidad systemd transitoria
`equipo-rango-vigilancia` y comandos de agregación).
Veredicto: `docs/banco_equity_rango_resultado.md`.

- **Series verificadas libres en disco el 2026-12-18:**
  equipo **6,800,000**, individual **6,810,000** (usadas
  hasta 6,700,000; sin manifiestos ni archivos con esas
  series). Semilla = serie + índice_perfil×100 + bloque, la
  misma en ambos brazos (cartas pareadas, arnés A-186).
- **Equipo:** tríos solo-C2 46 (BAS×3), 52 (SUE×3), 55
  (MSU×3), 50 (BAS-SUE-MSU), 53 (SUE-SUE-MSU) — el conjunto
  de B4 — × 8 perfiles PPL originales × 960 manos = 40
  unidades/brazo, **80 totales** (38,400 manos pareadas).
- **Individual:** las 3 marchas solas × 8 perfiles × 2
  bloques × 960 manos = 48 unidades/brazo, **96 totales**
  (15,360 manos por marcha y brazo). El corredor individual
  corre con su `--knobs` (extensión espejo del de equipo,
  agregada para este banco; sin knobs es el corredor de
  siempre, identidad verificada por su `--help` y por la
  expansión del conductor: 176 unidades = 80 + 96, fases y
  knobs correctos).
- **Agregación:** equipo con `aggregate_equipo_bancos.py`
  (resumen_b5_equipo.json); individual con
  `aggregate_rango_individual.py` (resumen_b5_individual
  .json, espejo pareado del anterior). Comandos exactos en
  el LANZAMIENTO.
- **Vara de firma:** z ≥ +1.5 y |Δ| ≥ 2 bb/100, Δ pareado
  ON − OFF, pooled y por trío/modelo.
- **Nada se adopta con el resultado:** la perilla queda en
  0.0; la adopción es palabra del Ingeniero.

### Si el mecanismo firmara en contra (alternativas cercanas, declaradas)

1. **α menor (0.5):** el exponente α·A crece con la línea
   acumulada; si B5 firma en contra, la primera sospecha es
   sobre-concentración en líneas largas (A=4–5 ⇒ razón de
   verosimilitud hasta 10^4–10^5 entre las nuts y el aire).
   Un banco α=0.5 es la iteración natural, no una puerta
   nueva.
2. **Fuerza con proyectos:** la v1 puntúa solo mano hecha;
   en turn un apostador con proyecto fuerte queda
   infra-pesado y la equity condicionada puede bajar de más
   contra perfiles que barrellean proyectos (la §13.3 ya lo
   declaraba). Incorporar proyectos a `s` es la iteración
   v2 del estimador, con la misma perilla.
3. Lo que NO sigue: otro piso de margen (medido y no
   firmado/firmado en contra en B1, torneo ×2 y river DB).
