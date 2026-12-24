"""Cerebros de DOBLE BOARD en el roster (decisión del Ingeniero, 2026-11-09, §14).

Dos cerebros, dos destinos:

- ``CEREBRO_1`` — BASE ESTABLE (precisión del Ingeniero,
  2026-11-09 15:56: no es un congelado permanente). El
  cerebro de doble board tal como quedó tras la integración
  DB (2026-11-09): el perfil EQUILIBRADO con TODAS las
  candidatas medidas en 0 (estreses §9.4/§10, tamaños,
  rangos §13). Su comportamiento ACTUAL es la línea base,
  fijada por la foto literal de sus 50 campos de ``Policy``
  aquí abajo — no deriva del preset EQUILIBRADO ni de los
  defaults de ``Policy``: si mañana alguien mueve el preset
  o los defaults, CEREBRO_1 no se entera… y si un cambio de
  código altera sus decisiones sin un porte asentado, la
  batería de regresión (``tests/test_cerebro_1_regression.py``,
  fixture ``tests/cerebro_1_fixture.json``) debe GRITAR.
  La regla: CEREBRO_1 no recibe nada sin probar; lo que
  CEREBRO_2 demuestre que funciona, validado en bancos,
  SÍ se le puede portar — cada porte actualiza la batería
  en el mismo acto, se verifica con su banco y se asienta.
  Es la base de regreso garantizada y el control de los
  bancos pareados de esta línea.

- ``CEREBRO_2`` — EL LABORATORIO, ensamblado y SENTABLE
  desde 2026-11-09 18:00 por orden expresa del Ingeniero
  («CEREBRO_2 tiene que quedar hoy, con torneo»). Es la
  foto de CEREBRO_1 más los componentes nuevos, cada uno
  con su nivel de evidencia DECLARADO abajo: sentarlo en
  el torneo es el experimento ordenado; la ADOPCIÓN a
  CEREBRO_1 sigue exigiendo la disciplina de siempre
  (puerta limpia + banco validado + su palabra). Comparte
  con el 1 la librería (cartas, evaluador, simulador) y
  jamás toca su política.

El examen final de la línea (§14): CEREBRO_1 contra
CEREBRO_2 y la familia rival en la misma mesa; quien gane
más bb/100 es el cerebro que se usa, y si CEREBRO_2 no le
gana a CEREBRO_1, se archiva con su autopsia sin haberlo
contaminado.
"""

from __future__ import annotations

from .brain import Policy

# Foto literal de EQUILIBRADO al congelar (2026-11-09):
# Policy() + safety_margin=0.06 (F2C) +
# position_postflop_margin_shift {SB,BB}+0.03 (F3B) +
# team_escalation_min_combined=0.75 (F1E), con el resto de
# campos en sus valores de ese día (todas las candidatas
# DB y de tamaños en 0/None, db_range_alpha=0.0).
# 2026-11-09 (§15): la foto gana el campo
# ``db_partner_protection`` en 0.0 (49 campos) — la regla
# nueva nace apagada en CEREBRO_1 y su comportamiento no
# cambia: la batería de regresión (128 decisiones + humo)
# quedó verde SIN regenerar la fixture de decisiones; solo
# se añadió la clave a ``policy_fields``.
# 2026-11-09 (§16): la foto gana el campo
# ``db_read_classes`` en False (50 campos) — la lectura
# categórica nace apagada en CEREBRO_1, con la misma
# mecánica: solo se añadió la clave a ``policy_fields`` y
# la batería debe quedar verde sin regenerar decisiones.
# 2026-11-10 (D3): la foto gana el campo
# ``folded_partner_dead_only`` en True (60 campos) — a
# diferencia de las candidatas, no nace «apagado»: es la
# CORRECCIÓN del socio foldeado fantasma ordenada por el
# Ingeniero (el foldeado está fuera; sus cartas solo son
# muertas). La batería no regenera decisiones: decide sin
# envoltura de inyección y su humo de mesa es de
# independientes — el cambio muerde en las rutas de banco y
# del programa cuando un socio ya foldeó, que es su punto.
# 2026-11-09 (§19): la foto gana los nueve campos de la
# corrección F-1 en su valor identidad (59 campos):
# ``db_read_table`` en "v1", el alivio de precio en 0.0 con
# sus umbrales declarados y el check-raise en False con
# sus umbrales — la mecánica mecánica de siempre: solo se
# añadieron las claves a ``policy_fields`` y la batería
# debe quedar verde sin regenerar decisiones. Los
# componentes F-1 se miden en CEREBRO_2 por brazos (§19.3)
# y NO forman parte del CEREBRO_2 registrado hasta que su
# escalera lo diga.
# 2026-11-12 (Punto 3 bomba): la foto gana el campo
# ``db_bomb_spr_raise_shift`` en 0.0 — la candidata de
# umbrales de compromiso por SPR nace apagada en ambos
# cerebros (CEREBRO_2 la hereda por la foto base y solo la
# candidata de su banco la pone en 0.20 vía replace); solo
# se añadió la clave a ``policy_fields`` y la batería debe
# quedar verde sin regenerar decisiones.
# 2026-12-08 (Cuadrilla C; docs/freno_db_holdem.md): la foto
# gana los cinco campos del FRENO ante resubida en doble
# board en su valor identidad (``db_reraised_brake`` en
# False y sus umbrales en los del §4 del informe): la regla
# nace apagada en ambos cerebros y su comportamiento no
# cambia; solo se añadieron las claves a la foto.
_CEREBRO_1_FIELDS: dict = {'safety_margin': 0.06, 'raise_edge': 0.15, 'raise_min_equity': 0.55, 'bet_min_equity': 0.6, 'one_sided_penalty': 0.2, 'scoop_bonus': 0.05, 'preflop_rel_margin': -0.12, 'preflop_rel_floor': 1.02, 'preflop_raise_rel_edge': 0.5, 'preflop_raise_min_rel': 1.15, 'position_preflop_margin_shift': {'UTG': -0.45, 'MP': -0.5, 'CO': -0.55, 'BTN': -0.6, 'SB': -0.5, 'BB': -0.3}, 'position_preflop_floor_shift': {'UTG': -0.05, 'MP': -0.05, 'CO': -0.08, 'BTN': -0.12, 'SB': -0.08, 'BB': -0.05}, 'position_postflop_margin_shift': {'SB': 0.03, 'BB': 0.03}, 'raises_preflop_rel_margin_per_raise': 0.0, 'raises_postflop_margin_per_raise': 0.0, 'reraised_preflop_rel_margin': 0.0, 'reraised_postflop_margin': 0.0, 'still_to_act_preflop_rel_margin_per_player': 0.0, 'team_call_carry': 0.0, 'team_no_expel': 0.0, 'team_invite_fraction': None, 'team_invite_partner_min_equity': 0.25, 'team_invite_min_combined': 0.6, 'team_sandwich_min_combined': None, 'team_escalation_min_combined': 0.75, 'team_escalation_fraction': 1.0, 'folded_partner_dead_only': True, 'range_discount_preflop': 0.0, 'range_discount_postflop': 0.0, 'range_discount_blind_extra': 0.0, 'induce_fraction': None, 'nuts_pot_tiers': None, 'nuts_street_fractions': None, 'protect_fraction': None, 'protect_min_equity': 0.4, 'protect_min_opponents': 2, 'checkraise_fraction': None, 'checkraise_min_equity': 0.7, 'checkraise_positions': ('UTG', 'MP'), 'db_preflop_penalty_scale': 1.0, 'db_raises_preflop_rel_margin_per_raise': 0.0, 'db_reraised_preflop_rel_margin': 0.0, 'db_quarter_stress': 0.0, 'db_bomb_spr_raise_shift': 0.0, 'db_strong_stress': 0.0, 'db_strong_partner_attenuation': 0.0, 'db_strong_components': 'ambos', 'db_range_alpha': 0.0, 'db_range_strength_mode': 'max', 'db_partner_protection': 0.0, 'db_read_classes': False, 'db_read_table': 'v1', 'db_f1_price_relief': 0.0, 'db_f1_price_pot_frac_max': 0.5, 'db_f1_price_min_improve': 0.25, 'db_f1_price_samples': 600, 'db_f1_checkraise': False, 'db_f1_checkraise_max_gap': 0.12, 'db_f1_checkraise_min_equity': 0.3, 'db_f1_checkraise_weak_mass': 0.45, 'db_reraised_brake': False, 'db_reraised_brake_max_call_pot_frac': 0.25, 'db_reraised_brake_max_call_stack_frac': 0.25, 'db_reraised_brake_min_strong_outs': 8, 'db_reraised_brake_range_discount': 0.0, 'sizing_tiers': ((0.75, 1.0), (0.65, 0.75), (0.0, 0.5))}

CEREBRO_1: Policy = Policy(**_CEREBRO_1_FIELDS)

# ============================================================
# CEREBRO_2 — ensamblado 2026-11-09 18:00 por orden expresa
# del Ingeniero. Base: la foto de CEREBRO_1. Componentes y
# su nivel de evidencia AL ENSAMBLAR (honestidad obligada:
# lo que no tiene medición no entra; lo que entró sin
# puerta limpia entra DECLARADO como experimento):
#
# 1. LECTURA CATEGÓRICA v2 (§16, `db_read_classes=True`):
#    SENTADA como el experimento del torneo. Evidencia:
#    módulo verificado contra el evaluador (diferencial
#    exacto) y contra classify_hand; spots de aceptación
#    nº 1 (poda por bloqueadores: color a las nuts = 0 con
#    el A♥ del socio) y nº 2 (techo de la mesa) VERDES a
#    nivel módulo y a través de decide(); composición con
#    la protección probada por tests (precedencia por
#    spot). EN MEDICIÓN al ensamblar: calibración de la
#    lectura sola en curso (serie 810000; bloque 0 con 496
#    eventos, puntuación pendiente) y puerta del Libro en
#    curso (parcial 47/120: convierte 1/8 de los perdedores
#    que el control paga, rompe 2/36 defendibles; MAE de la
#    equity condicionada 0.0782 contra 0.0882 de la
#    uniforme en esos spots). La puerta NO está limpia:
#    quien lea esto no debe tomar el torneo por adopción.
#    ACTUALIZACIÓN (misma noche): la calibración cerró —
#    la posterior gana al prior en log-loss (2.781 vs
#    2.991 conjunta; top-3 por board 86 %/83 %; ECE
#    0.013/0.012) con sesgos declarados de la tabla v1
#    (full y hechas fuertes infra-leídas ~2×; dos pares y
#    proyecto de escalera sobre-leídos ~2×) — y la PUERTA
#    DEL LIBRO CERRÓ **SUCIA**: convierte 5/38 perdedores
#    que el control paga (13.2 %; la regla exige ≥ 50 %),
#    rompe 4/76 defendibles (5.3 %); por firma, cuarteo
#    5/26 y empate/segunda-mejor 0/12; MAE condicionada
#    0.0959 vs 0.1122 uniforme. El estimador mejora y la
#    lectura lee, pero NO separa las decisiones del Libro:
#    nada de esto se porta a CEREBRO_1. El torneo de hoy
#    es el carril que queda para medirla en mesa.
# 2. PROTECCIÓN DEL SOCIO (§15, `db_partner_protection`):
#    HUECO DECLARADO (κ = 0.0). Su puerta A cerró LIMPIA
#    (no-daño) y su puerta B corre en su misión; entra con
#    el κ que su puerta elija (0.5 o 1.0), asentado por su
#    misión §15.2.5 o por merge declarado aquí, ANTES de
#    cualquier banco del cerebro compuesto. La precedencia
#    por spot con la lectura ya está implementada y
#    probada: donde la protección dispara, manda ella.
# 3. EQUITY ESCALAR POR RANGOS (§13): medida dos veces y
#    SUCIA en ambas puertas (v1 y v1.1) → NO entra
#    (α = 0.0). Archivada con su autopsia en §13.6.
# 4. ESTRESES §9.4/§10 y su variante estrecha: medidos
#    NEUTROS / no confirmados en validación → quedan en 0.
# 5. LÍNEA DE TRAMPA (§13.8): NO es componente todavía; el
#    techo de la mesa se computa y se expone con la
#    lectura. Su caza (spots donde tocaba inducir/empujar)
#    es parte del ciclo de fallas del torneo; si se
#    confirma y se construye, entrará como componente
#    aislado con su medición, no por relleno.
_CEREBRO_2_FIELDS: dict = {
    **_CEREBRO_1_FIELDS,
    'db_read_classes': True,
    # Punto 2 de la cola de mejoras en bomba, FIRMADO el
    # 2026-11-12: defensa contra cuarteo con estrés 0.5.
    # Cribado (semillas 997000): Δ pareado +29.37 ± 14.78
    # bb/100, z +1.99; validación fresca (semillas 998000):
    # Δ +33.90 ± 13.86, z +2.45; pooled: Δ +31.63 ± 10.13,
    # z +3.12 — vara declarada (fresco z ≥ +1.5 Y pooled
    # z ≥ +2) cumplida en ambos términos. Detalle en
    # benchmarks/db_bomba_estado.md. CEREBRO_1 NO se toca.
    'db_quarter_stress': 0.5,
    # FRENO ANTE RESUBIDA (ESP), ADOPTADO el 2026-12-13 en la
    # marcha BASE (docs/adopciones_2026-12-13.md, Fase 5): la
    # foto de CEREBRO_2 es la base de las marchas de
    # cerebro2_variantes y la marcha C2_BASE firmó con su
    # propio banco (serie fresca 3,300,000, mismo diseño del
    # banco 3 de SUELTO): Δ pareado +29.51 ± 8.99 bb/100,
    # z +3.28, n=14,880; D6 folds 4.1% → 91.5%; CALL final
    # −48.1 → +3.7 bb/100. En SUELTO ya estaba encendido desde
    # la Fase 1 (banco 3, z +1.99). CEREBRO_1 NO se toca.
    'reraised_brake': True,
    # CORTE DE PRECIO DEL FRENO POSTFLOP (brazo PRECIO del
    # banco 7,150,000, ADOPTADO el 2026-12-24 por orden
    # expresa del Ingeniero): el tope de pot odds para que
    # el freno deje pagar pasa de 0.25 a 1/3 exacto en las
    # marchas C2 con freno. El individual firmó en ambas
    # marchas — BASE Δ +6.43 bb/100, z +4.49; SUELTO
    # Δ +3.63, z +2.79; pooled Δ +5.03, z +5.20 (documento:
    # docs/banco_rama_postflop_resultado.md del clon
    # cerebro-freno-rama-equity). La fase de equipo seguía
    # en curso al adoptarse (31/64) y su veredicto se
    # asentará al cierre. El default de la clase Policy
    # queda en 0.25 y CEREBRO_1 NO se toca.
    'reraised_brake_max_call_pot_frac': 1.0 / 3.0,
    # EQUITY CONTRA RANGO EN BOARD SENCILLO, ADOPTADA el
    # 2026-12-19 por palabra del Ingeniero (banco
    # B5-EQUITY-RANGO-SB, docs/banco_equity_rango_resultado.md):
    # firmó fuerte en ambos cortes — equipo Δ +33.08 ± 4.67
    # bb/100, z +7.08 (neto −27.17 → +5.91); individual
    # Δ +21.31 ± 2.77, z +7.68, las tres marchas firman solas.
    # Vive en la foto CEREBRO_2 y la heredan las tres marchas
    # C2 (BASE/SUELTO/MUY_SUELTO) vía cerebro2_variantes.
    # CEREBRO_1 NO se toca (queda en 0.0).
    'sb_range_alpha': 1.0,
    # ESCALADO POR TAMAÑO DE LA APUESTA, ADOPTADO el
    # 2026-12-20 por palabra del Ingeniero (banco
    # B6-EQUITY-RANGO-TAMAÑO, docs/banco_equity_rango_tamano_
    # resultado.md): firmó en ambos cortes — equipo
    # Δ +12.44 ± 2.93 bb/100, z +4.25 (neto +13.52 → +25.95);
    # individual Δ +5.98 ± 2.09, z +2.86 (neto −10.58 → −4.60).
    # El exponente pasa a α·A·(1 + β·r) con β=1.0 en las tres
    # marchas C2 vía esta foto. CEREBRO_1 NO se toca (0.0) y
    # el default de la clase Policy queda en 0.0.
    'sb_range_bet_mult': 1.0,
}

CEREBRO_2: Policy = Policy(**_CEREBRO_2_FIELDS)

# El roster de cerebros propios de doble board. La familia
# rival vive en ``db_rivals.DB_RIVALS``; los estilos no se
# mezclan con los cerebros propios.
DB_BRAINS: dict[str, Policy] = {
    "CEREBRO_1": CEREBRO_1,
    "CEREBRO_2": CEREBRO_2,
}
