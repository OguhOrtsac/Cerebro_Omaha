# Re-medición A-186 — Banco 6 (Mata Ases): preparación e inventario

Fecha: 2026-12-13. Cuadrilla de preparación (análisis y documentos;
sin correr bancos, sin tocar código). Fuentes: expediente Mata Ases
en `plo6-engine/docs/mataases_*.md`, con foco en
`mataases_cerebro_v3.md` (§§6–17), `mataases_programa.md` y los
informes de Fases 1–5. Complementa — y en un punto corrige el
alcance de — `remedicion_a186_plan_bancos3a6.md` §Banco 6.

Regla de la re-medición: solo se re-miden **veredictos de adopción
(o de no-adopción / retención) que descansaron en Δ pareados** del
arnés pre-A-186. Lo descriptivo, lo de un solo brazo y lo
determinista NO se re-mide. Vara: **z ≥ +1.5 y |Δ| ≥ 2/100** en
cribado; adopción solo tras validación fresca (fresca z ≥ +1.5 y
pooled z ≥ +2), como declaró el programa del frente. Unidad del
EE: **el bloque** (diferencias pareadas por bloque, 12 bloques por
brazo-configuración en todos los diseños del frente). Series: se
reusan las series originales de cada banco (mismas cartas; la
disciplina de semillas puras A-186 es lo que cambia), igual que en
los bancos 1–5 del plan general. Salidas nuevas bajo
`benchmarks/remedicion_a186/mataases/`; los JSON originales no se
pisan.

---

## 1. Inventario completo de veredictos del frente

### A. Adopción vigente que SÍ descansó en Δ pareados — RE-MEDIR

| # | Veredicto | Banco original | Diseño | Serie | Original (bajo salvedad) |
|---|---|---|---|---|---|
| A1 | **Conjunto ABC adoptado** como núcleo v3 (§12) | Cribado v3 + validación fresca (`run_mataases_v3.py`, `run_mataases_v3_validacion.py`) | Brazos A, B, C, D, ABC, ABCD vs control v2; solo y trío; 12 bloques × 200 por brazo-config (cribado 108 bloques); validación: CONTROL vs ABC, 12 × 200, solo y trío | Cribado 997000–997011; validación 988000–988011 | Cribado: A solo z +1.72, B solo z +3.13, C no firmó, D no firmó (z +1.00); ABC solo z +4.83, trío z +11.20. Validación fresca: solo Δ +15,067.2 ± 6,613.5 (z +2.28), pooled z +4.76; trío Δ +80,969.9 ± 10,372.4 (z +7.81), pooled z +13.10 → vara de adopción cumplida en ambas configs |
| A2 | **Libro de cartas vistas (A-106) cableado y retenido** sobre el v3 | §14 (`run_mataases_v3_libro.py`) y §15 libro+volteo (`run_mataases_v3_libro_volteo.py`) | ABC (referencia) vs ABC+libro; solo y trío; 12 × 200 por brazo-config (48 bloques por banco). §15: ambos brazos bajo volteo, aísla el valor marginal del libro en el mundo real | §14: 974000–974011; §15: 973000–973011 | §14 solo: Δ +7,415.7 ± 4,917.5, **z +1.51** (firma de cribado: «el libro suma en solo»); trío z −0.59 (sin daño). §15: solo z −0.81, trío z +0.88 — sin daño en ninguna celda → el libro permanece cableado. La retención descansa en estos dos pareados |

### B. No-adopciones que SÍ descansaron en Δ pareados — RE-MEDIR

| # | Veredicto | Banco original | Diseño | Serie | Original (bajo salvedad) |
|---|---|---|---|---|---|
| B1 | Candidata E (margen ROCA en trío) NO adoptada, OFF | §17 (`run_mataases_perfil_roca.py`) | `ABC_libro_volteo` vs `ABCE_libro_volteo` (margen 0.06); solo y trío; 12 × 200 (48 bloques). Vara propia: adopción solo si z ≥ +1.5 en trío y Δ = 0 en solo por construcción | 976000–976011 | Trío Δ +1.46 ± 1.46, z +1.00 (un solo bloque se mueve); solo Δ 0.0 exacta → no firmó |
| B2 | Fase 2 — margen de pago final (`cond_call_margin` 0.04/0.08) NO adoptado, queda 0.0 | `run_mataases_fase2.py` | M000/M004/M008, configs solo y trío, mesa 7; 12 × 200 por brazo-config (72 bloques) | 984000–984011 | Solo M008 z +0.88; trío M004 z +1.08, M008 z +1.07 → ningún margen firmó |
| B3 | Fase 3 — puerta D a mesa corta NO firma, sigue OFF | `run_mataases_fase3.py` (solo brazos ABCD vs ABC) | solo4 y solo3; 12 × 200 por brazo (dentro del banco de 60 bloques) | 966000–966011 | solo4 Δ +1,063.6/100 (z +1.26); solo3 Δ −1,014.3 (z −0.80) → signos opuestos, no firmó |
| B4 | Fase 4 — el voto: candidata VCAND vale 0, no adoptada | `run_mataases_fase4.py` | REPARTO / V0 / VCAND (margen candidato +0.20); configs solo7, trio7, solo4, solo3; 12 × 200 por brazo-config (144 bloques). Comparación primaria declarada: VCAND − V0. Mundo: volteo ON + libro ON | 960000–960011 (validación reservada 961000–961011, sin usar) | VCAND − V0 = **0.0 exacto, SE 0.0** en las 4 configs (identidad estructural: 1 voto pivotal en 9,600 manos) |
| B5 | Fase 5 — tamaños (F033, DOCT) y sims (S60, S60C) NO adoptados | `run_mataases_fase5.py` | CTRL/F033/DOCT/S60/S60C, solo, mesa 7; 12 × 200 por brazo (60 bloques). Validación pre-declarada si firmaba: 955100–955111 (no corrió) | 955000–955011 | F033 z −0.39, DOCT z −0.83, S60 z +0.10, S60C z +0.24 → nada firmó |

### C. Pareados SIN adopción en juego — fuera del banco 6, con causa

- **§13 Volteo** (`run_mataases_v3_volteo.py`, serie 989000–989011,
  12 × 200, solo y trío): Δ pareada con/sin volteo (trío
  z −2.24 firmado). El propio expediente declara: «es medición de
  mundo, no candidata: ningún default cambia con este banco». No
  es un veredicto de adopción; es la foto del nivel real del
  cerebro adoptado. Fuera. (Si el Ingeniero quiere la foto
  re-medida, es un banco aparte, no parte del veredicto A1.)
- **Fase 4, V0 − REPARTO** (agrupado z −1.64): la regla `casa_voto`
  es regla de la casa del Ingeniero, no candidata; el expediente
  declara «no hay adopción en juego». El brazo REPARTO corre
  dentro del diseño B4 como referencia descriptiva, sin veredicto.
- **Fase 3, pareja4 (2v2)**: un solo brazo (ABC) contra cero —
  nivel −1,041.5/asiento/100, z −0.39. No es Δ pareado ni
  veredicto de adopción: es la **celda abierta declarada** del
  frente (la capa de equipo a mesa corta sin nivel demostrado).
  Fuera de la re-medición; sigue abierta como pregunta, no como
  veredicto bajo salvedad.

### D. Determinista / un solo brazo / descriptivo — NO se re-mide

- **Fase 1** (mundo real completo, serie 987000): sin candidata,
  lectura descriptiva declarada, sin pareado (la regla de
  liquidación cambia la estructura de la mano). Niveles de un
  brazo; no hay Δ de adopción que re-medir.
- **§16 Diagnóstico por perfil** (serie 979000, 8 × 200): tanda
  instrumentada de un solo brazo con criterio de fuga declarado;
  su producto (autorizar la candidata E) ya está en B1. El
  diagnóstico en sí no es un Δ de adopción.
- **Fase 3 §3 / E2**: cierre por censo de frecuencia (2–7 eventos
  estrictos por 2,400 manos, neto ≈ 0) — conteo descriptivo, no
  Δ pareado.
- **Fase 4 §1 Auditoría del estimador**: contraste por evento
  sobre brazos V0 y re-simulación de estados registrados —
  descriptivo/diagnóstico (G2), no banco de adopción. (Sus
  estados salen de los brazos V0 de B4; si B4 se re-corre, la
  auditoría podría recomputarse, pero no es un veredicto.)
- **Auditoría de falsación, calibración (982000), lectura
  (983000), autopsia (995000), equipos (977000), puente (978000),
  campaña (981000), farol (991000) y farol-lectura (993000),
  diagnóstico D (998500), tabla de referencia (2,000 sims)**:
  descriptivos, de calibración o de un solo brazo; ningún
  veredicto de adopción descansa en ellos.
- **Estudio v2 y banco de tamaños v2** (985000): previo al preset
  v3; sus lecturas fueron insumo histórico del diseño v3, no
  adopciones vigentes. Fuera (igual que declara el plan de
  bancos 3–6).
- **G3 y G8**: preguntas abiertas declaradas, sin banco ni
  veredicto. Fuera por inexistencia de Δ que re-medir.

---

## 2. Declaración `split_margin_fraction`

- **Único brazo candidato que la toca: VCAND de la Fase 4 (B4)**,
  con el margen candidato **+0.20** fijado por la auditoría de la
  Etapa A. Se re-mide **con el signo tal como está implementado**
  en el código: la convención implementada es la inversa de la
  que declara el docstring (asentado en Fase 4 §1: SEGURO +0.05
  «reparte más fácil» en realidad continúa más fácil; AGRESIVO
  −0.05 al revés). **La corrección del signo NO está autorizada**
  — es decisión pendiente del Ingeniero — y esta preparación no
  la toca.
- **V0 no la toca** (margen 0.0 del preset) y el preset adoptado
  **EQUILIBRADO (0.0) es inmune**: ningún veredicto A1/A2/B1–B3/B5
  depende del signo.
- Los presets v2 SEGURO (+0.05) y AGRESIVO (−0.05) existen en
  `mataases_brain.py` (líneas 711/720 en ambos árboles), pero sus
  bancos son el estudio v2, fuera del alcance (§1.D). Ningún
  brazo del banco 6 corre con esos presets.
- Fase 1 juega `casa_voto` con EQUILIBRADO (0.0): inmune, y de
  todos modos está fuera (§1.D).

---

## 3. Diseños listos para ejecutar (cuando el coordinador llegue al banco 6)

Mundo común de los bancos del expediente v3 (salvo donde se
anota): mesa 7, mundo prof (stack 5,000, ante 10, recarga
individual al ≤20%), campo fuerte a 40 sims, héroe EQUILIBRADO
a 20 sims, siembra por asiento, liquidación `reparto` con tope
A-101. Fases 2–5 usan el mundo estándar de sus informes (Fase 4:
volteo ON + libro ON; Fase 5: volteo + libro, mesa
`V3LibroProfTable`). Todos: 12 bloques × 200 manos por
brazo-configuración, EE por bloque, checkpoint por bloque,
conductor idempotente con rutas absolutas, salidas en
`benchmarks/remedicion_a186/mataases/<banco>/`.

| Banco | Corredor (origen plo6-engine) | Brazos y configs | Serie | n total | Vara |
|---|---|---|---|---|---|
| A1 cribado | `run_mataases_v3.py` | A, B, C, D, ABC, ABCD vs control v2; solo y trío | 997000 | 108 bloques / 21,600 manos | z ≥ +1.5 y \|Δ\| ≥ 2/100 por puerta/conjunto |
| A1 validación | `run_mataases_v3_validacion.py` | CONTROL vs ABC; solo y trío | 988000 | 48 bloques / 9,600 manos | Adopción: fresca z ≥ +1.5 **y** pooled (cribado re-medido + fresca) z ≥ +2, \|Δ\| ≥ 2/100, por config |
| A2 libro | `run_mataases_v3_libro.py` | ABC vs ABC+libro; solo y trío | 974000 | 48 bloques / 9,600 manos | Firma en solo z ≥ +1.5; daño = z ≤ −1.5 en cualquier config |
| A2 libro+volteo | `run_mataases_v3_libro_volteo.py` | ABC_volteo vs ABC_libro_volteo; solo y trío | 973000 | 48 bloques / 9,600 manos | Daño = z ≤ −1.5; sin daño → el libro se queda |
| B1 candidata E | `run_mataases_perfil_roca.py` | ABC_libro_volteo vs ABCE_libro_volteo (0.06); solo y trío | 976000 | 48 bloques / 9,600 manos | z ≥ +1.5 en trío y Δ solo = 0 por construcción |
| B2 Fase 2 | `run_mataases_fase2.py` | M000/M004/M008; solo y trío | 984000 | 72 bloques / 14,400 manos | z ≥ +1.5 y \|Δ\| ≥ 2/100 vs M000 |
| B3 Fase 3 (puerta D) | `run_mataases_fase3.py` | ABC vs ABCD en solo4 y solo3 (pareja4 fuera, §1.C) | 966000 | 48 de los 60 bloques originales | z ≥ +1.5 y \|Δ\| ≥ 2/100 por tamaño |
| B4 Fase 4 | `run_mataases_fase4.py` | REPARTO/V0/VCAND; solo7, trio7, solo4, solo3. Primaria: VCAND − V0 | 960000 | 144 bloques / 28,800 manos | z ≥ +1.5 y \|Δ\| ≥ 2/100; identidad esperada VCAND−V0 = 0 |
| B5 Fase 5 | `run_mataases_fase5.py` | CTRL/F033/DOCT/S60/S60C; solo | 955000 | 60 bloques / 12,000 manos | z ≥ +1.5 y \|Δ\| ≥ 2/100 vs CTRL |

**Sin extensiones**: ningún diseño original del banco 6 declara
extensión salvo la validación ya incluida en A1 y las series de
validación reservadas de Fase 4 (961000) y Fase 5 (955100), que
solo corren si un cribado re-medido firma — y firmar en la
re-medición no adopta nada por sí solo: la adopción sigue
esperando la palabra del Ingeniero.

**Orden sugerido dentro del banco 6** (de mayor a menor peso de
adopción): A1 (la adopción misma) → A2 (retención del libro) →
B1 → B2 → B3 → B4 → B5. B4 es el más pesado (144 bloques) y su
resultado esperado es identidad exacta; si el coordinador
necesita recortar, B4 puede verificarse primero en una config
(solo3, donde ocurrió el único voto pivotal) antes de correr las
cuatro — declarado aquí como opción, no como diseño corrido.

### Verificaciones previas a correr (pendientes, no hechas)

1. **Porte de corredores**: los `run_mataases_*.py` viven en
   `plo6-engine/benchmarks/` y **aún no están** en
   `cerebro-paquete2/benchmarks/` (verificado por listado
   2026-12-13: solo están los corredores de bancos 1–5 y
   `remedicion_a186/`). El plan de bancos 3–6 los daba por
   portados; hay que portarlos y comprobar que resuelven la
   `src/` de paquete2 (arnés A-186) y no la de plo6-engine,
   antes de correr cualquier bloque.
2. **Guarda anti-contaminación del arnés v3**: `_BASE_V3` con los
   cuatro interruptores explícitamente en False (§12 del
   expediente) debe verificarse en el árbol de paquete2 antes de
   A1 — sin ella, todo brazo nacería ABC y el cribado no sería
   reproducible.
3. **Discrepancia de cifras de validación**: el expediente v3
   §11/§12 asienta fresca solo z +2.28 / pooled +4.76 y trío
   +7.81 / +13.10; `mataases_programa.md` §1 cita fresca solo
   z +3.45 / pooled +4.94 y trío +8.32 / +13.86. Este inventario
   usa las del expediente v3 (recomputadas desde bloques según
   §11). La re-medición debe agregar desde los bloques nuevos y
   no mezclar ambas fuentes.
4. **Serie 960000 (Fase 4)** coincide numéricamente con el mapa
   de semillas del banco de bomba (960000–965011 según §11 del
   expediente): es otro arnés y otro mundo, sin efecto sobre el
   pareo interno de Mata Ases; se declara para que nadie la
   «corrija» a mitad de corrida.
5. En B4, el brazo VCAND exige `mataases_fase4/margen_candidata.json`
   (sin ese archivo el corredor se niega a correr, por diseño):
   verificar su presencia/porte con el valor +0.20 de la auditoría.

---

## 4. Resumen para el coordinador

- Re-medir: **A1** (cribado + validación ABC), **A2** (libro y
  libro+volteo), **B1** (candidata E), **B2** (Fase 2), **B3**
  (Fase 3 puerta D), **B4** (Fase 4 voto), **B5** (Fase 5).
  Total: 624 bloques / 124,800 manos al diseño original completo.
- El plan de bancos 3–6 cubría B2–B5 pero **omitía A1, A2 y B1**:
  la adopción misma del conjunto ABC, la retención del libro y
  la candidata E son veredictos de adopción/no-adopción sobre
  Δ pareados y quedan bajo la misma salvedad A-186. Incluirlos
  es la corrección de alcance de esta preparación.
- `split_margin_fraction`: solo B4-VCAND la toca (+0.20, signo
  como está implementado, sin corregir; EQUILIBRADO inmune).
- Fuera, con causa asentada en §1.C–D: §13 volteo, V0−REPARTO,
  pareja4, Fase 1, §16, E2, auditoría del estimador, bancos
  descriptivos/de calibración y estudio v2, G3 y G8.
- Nada se adopta ni se enciende con los resultados: eso espera
  la palabra del Ingeniero Hugo Ortsac.
