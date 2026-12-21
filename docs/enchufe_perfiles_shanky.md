# Enchufe de perfiles Shanky como modelos de Hold'em (2026-12-08)

Pedido del Ingeniero Hugo Ortsac: Shanky («Chucky») ya tenía
todos los perfiles, incluidos muchos de MTT, que servían; hay
que pasarlos a ser nuestros, con nuestra programación, y
subirlos al cerebro para tener de dónde escoger. Desde el
Super Panel el administrador debe poder cambiarle el perfil a
un jugador de Hold'em SIN que truene el juego — igual que hoy
se cambia el modelo a jugadores de PLO5 en plena sesión — y el
catálogo va: primero los default actuales, etiquetados en
verde «los dos que le siguen», y después todos los demás.

**Estado: construido y verificado EN LOCAL. Nada desplegado.**
El despliegue a la caja es un paso aparte, con palabra del
Ingeniero y en ventana limpia (hay sesiones vivas).

---

## 1. Inventario: los 35 perfiles

Los textos viven en `data/shanky_holdem/` del repo (copia de
la librería Shanky del proyecto). Clasificación cash/MTT: la
de origen (los dos paquetes del autor, HoldemCashprofiles y
HoldemTourneyProfiles), completada por el contenido en los
sueltos (kamakazi se declara «Cash v1» en su propio texto;
itmstrike y sng son de torneo por nombre y por sus reglas de
stack; ticketmaster decide por `stacksize` en 40+ reglas: es
de SNG). Cobertura = reglas que nuestro intérprete sabe
ejecutar (las demás quedan marcadas y nunca disparan; ver
`ppl.py: coverage()`).

### Cash (17)

| Modelo (panel) | Archivo | Reglas | Cobertura |
|---|---|---:|---:|
| SHANKY_SHAPESHIFTER ★ | shapeshifter v.17.txt | 324 | 100.0 % |
| SHANKY_SIXPACK | 6pack.txt | 63 | 100.0 % |
| SHANKY_BEEP | beep.txt | 12 | 100.0 % |
| SHANKY_DOODLE | doodle.txt | 1,056 | 100.0 % |
| SHANKY_FIXED_LIMIT_HU | fixedlimitheadsup.txt | 158 | 100.0 % |
| SHANKY_GRINDER | Grinder.txt | 960 | 100.0 % |
| SHANKY_KAMAKAZI | kamakazi.txt | 574 | 99.8 % (1 regla) |
| SHANKY_LITTLEGREEN | littlegreen.txt | 10 | 100.0 % |
| SHANKY_LITTLEGREEN2 | littlegreen2.txt | 10 | 100.0 % |
| SHANKY_LUCKY1_6MAX | Lucky1_6max.txt | 656 | 100.0 % |
| SHANKY_MODERNMIKECASH | modernmikecash.txt | 379 | 100.0 % |
| SHANKY_TIGHTTOM | tighttom.txt | 148 | 100.0 % |
| SHANKY_TIMIDTOM | timidtom.txt | 70 | 100.0 % |
| SHANKY_TRAPPERTOM | trappertom.txt | 169 | 100.0 % |
| SHANKY_TRICKYTOM | trickytom.txt | 163 | 100.0 % |
| SHANKY_TYRANTTOM | tyranttom.txt | 251 | 100.0 % |
| SHANKY_WILDBILL | wildbill.txt | 262 | 100.0 % |

### MTT / SNG (18)

| Modelo (panel) | Archivo | Reglas | Cobertura |
|---|---|---:|---:|
| SHANKY_MILLENNIUM_MTT ★ | MillenniumMTTv.49.txt | 2,194 | 100.0 % |
| SHANKY_GUSHANSEN_MTT | GusHansenMTT.txt | 3,256 | 100.0 % |
| SHANKY_ITMSTRIKE_A | itmstrikeA.txt | 1,750 | 100.0 % |
| SHANKY_ITMSTRIKE_C | itmstrikeC.txt | 1,749 | 100.0 % |
| SHANKY_KILLPHIL_MTT | KillPhilMTT.txt | 629 | 100.0 % |
| SHANKY_LION_MTT | LionMTTv.10.txt | 1,202 | 100.0 % |
| SHANKY_LOOSENLUCKY_MTT | Loosenluckymtt.txt | 644 | 100.0 % |
| SHANKY_MINISTACKER_MTT | MinestackerMTTv.7.3.txt | 982 | 100.0 % |
| SHANKY_MODERNMIKE_MTT | modernmikemtt.txt | 1,715 | 100.0 % |
| SHANKY_MTT | mtt.txt | 1,168 | 100.0 % |
| SHANKY_SEVEN | Sevenv.2.txt | 1,066 | 100.0 % |
| SHANKY_SNG | sng.txt | 91 | 100.0 % |
| SHANKY_THEFIXER_SNG | TheFixerSNG.txt | 1,339 | 100.0 % |
| SHANKY_TICKETMASTER | ticketmaster.txt | 68 | 100.0 % |
| SHANKY_TICKETMASTER3 | ticketmaster3.txt | 70 | 100.0 % |
| SHANKY_TICKETMASTER5 | ticketmaster5.txt | 70 | 100.0 % |
| SHANKY_WEBBER_MTT | WebberMtt.txt | 222 | 100.0 % |
| SHANKY_WILDBILL_MTT | wildbillmtt.txt | 262 | 100.0 % |

★ = los dos recomendados del laboratorio (ver §3).

**Excluidos, declarados:** `optionsdoodle.txt` y
`optionsmtt.txt` (juegos de opciones de otros perfiles, 0
reglas: no son perfiles) y `holdem.ppl` / `mtt.ppl` (binarios
compilados del bot original: nuestro intérprete lee texto, no
binario). Notas: `beep` es un perfil de demostración del autor
(avisa con manos premium y foldea lo demás) — queda en el
catálogo, etiquetado como demostración. `fixedlimitheadsup`
es de límite fijo heads-up: corre por el mismo intérprete con
la traducción no-limit del enchufe (sus tamaños son los que
pida el perfil, recortados a lo legal por la cola común).

## 2. El cableado

Piezas nuevas:

- **`src/plo6_engine/holdem_profiles.py`** — la traducción
  NO-LIMIT de la acción PPL a `Decision` y el jugador de
  perfil. Es el porte declarado de la traducción del banco
  justo (`benchmarks/run_shanky_bench.py`, 2026-11-05), con
  su misma semántica: `raisemax` = all-in real, mínimo NL =
  vigente + última subida (o la ciega al abrir), `raisepot` =
  igualar + el bote tras igualar. La traducción de `ppl.py`
  sigue siendo pot-limit (es la del banco de Omaha) y no se
  tocó.
- **`app_local/holdem_model_core.py`** — el catálogo y el
  registro (§3), el almacén de selecciones por asiento con
  **fijación por mano**, la caché de perfiles parseados y de
  jugadores (variables de usuario por mano), y
  `build_ppl_state`: el `PPLState` del héroe construido desde
  la foto viva de la sesión (`TableSession.snapshot()`), el
  MISMO estado que alimenta a `holdem_brain`, traducido al
  vocabulario del intérprete como hace el adaptador del
  banco (`HoldemPPLTable._build_state`): conteos por calle
  desde el `action_log` (la primera acción agresiva de la
  calle es «bet», las demás «raise»; los posteos no cuentan),
  posiciones preflop de raiser/caller sobre el orden teórico,
  subidas desde la última acción del héroe, `still_to_act`
  del `decision_context` de la sesión. Aproximaciones
  declaradas: `opponents_on_flop` = rivales que no foldearon
  preflop (exacto salvo salidas de mesa a mitad de mano).
- **`feed_core._holdem_advice`** — si el asiento tiene un
  modelo SHANKY_* fijado para esta mano, decide el intérprete
  (`_holdem_advice_shanky`); si no, el cerebro de Hold'em de
  siempre, bit a bit. La decisión Shanky pasa por la MISMA
  cola común que la del cerebro: recorte de subida a lo
  legal, guarda FOLD→CHECK con `to_call == 0`, validación de
  frescura contra el estado vigente y corrección del CALL al
  monto vigente. La equity se simula con los mismos sims del
  servidor SOLO como dato informativo (la foto y el registro
  la muestran; la decisión es del perfil) y la explicación lo
  declara (`equity_informativa: true`, `engine: shanky_ppl`,
  la regla que disparó en `ppl_rule`).

### Decisión de capas: la puerta ICM NO se apila

Los perfiles MTT traen su propia lógica de torneo (juegan por
stack en ciegas, con sus push/fold por reglas), y los de cash
se midieron sin puerta encima. Apilar nuestra puerta
ICM/burbuja sobre un perfil Shanky sería una mezcla sin medir
que además reescribiría decisiones del perfil (la puerta
puede convertir un CALL del perfil en FOLD). **Elegido: el
perfil decide solo; la puerta ICM se omite en la ruta Shanky
y la omisión queda anotada** en la explicación
(`tournament.puert
...[truncated 6579 chars]