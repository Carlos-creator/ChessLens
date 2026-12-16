# Arquitectura: overlay de ajedrez en tiempo real

Proyecto académico. Demo en vivo entre dos cuentas propias, con permiso.

## 1. Plataforma: primero PC, después Android

| | PC (Python) primero | Android desde el día 1 |
|---|---|---|
| Iteración | Segundos: editar y correr | Minutos: compilar, instalar, dar permisos |
| Captura | `mss`, ~5 ms, sin permisos | MediaProjection: permiso en cada sesión y notificación obligatoria |
| Overlay | Ventana Qt transparente y click-through | `SYSTEM_ALERT_WINDOW` y servicio en primer plano |
| Motor | Stockfish nativo, GPU para RL | Stockfish NDK o ONNX Runtime Mobile, con poca CPU y batería |
| Depuración de visión | Guardar imágenes, pytest y notebooks | Logcat y transferir archivos |
| Riesgo | Bajo | Alto: se pierden semanas en permisos antes de validar la idea |

**Decisión:** el MVP va en PC. Desde el día 1 son portables tres cosas:
1. **El contrato del motor** (`Engine` / UCI). En Android se usa el mismo protocolo con Stockfish NDK o con el agente propio.
2. **Los modelos en ONNX**: el clasificador de casillas (semana 3) y la red del agente RL. ONNX Runtime corre igual en PC y en Android.
3. **La lógica de clasificación de jugadas**. Es pura y no depende de la pantalla. Se porta a Kotlin o se ejecuta como servicio local.

## 2. Arquitectura desacoplada

```
 ┌──────────────┐  imagen BGR   ┌───────────────────┐  colocación  ┌──────────────┐
 │ 1. Captura   │──────────────▶│ 2. Visión → FEN   │─────────────▶│ 3. Tracker   │
 │ mss (región) │               │ locator +         │  (8x8)       │ turno, enroque│
 └──────────────┘               │ TemplateClassifier│              │ jugada jugada │
        ▲                       │ (→ CNN ONNX sem.3)│              └──────┬───────┘
        │                       └───────────────────┘                     │ chess.Board
        │                                                                 ▼
 ┌──────┴───────┐  FrameResult  ┌───────────────────┐   Analysis   ┌──────────────┐
 │ 6. Overlay   │◀──────────────│ 5. Revisor en vivo│◀─────────────│ 4. Engine    │
 │ Qt: flecha,  │               │ clasificación +   │  (multipv 2) │ interfaz común│
 │ ícono, barra │               │ comentario        │              ├──────────────┤
 │ eval, texto  │               └─────────┬─────────┘              │ Stockfish UCI│
 └──────────────┘                         │ fin de partida         │ Minimax (py) │
                                          ▼                        │ Agente RL ←──┼─ uci_server
                                ┌───────────────────┐              │ (ONNX+MCTS)  │
                                │ 7. Post-partida   │              └──────────────┘
                                │ HTML profesor +   │
                                │ PGN anotado       │
                                └───────────────────┘
```

- **Motor intercambiable.** Todo motor implementa `Engine.analyse(board, ms, multipv)`. Con `--engine uci:"<cmd>"` se carga cualquier ejecutable UCI. `chess_overlay.engines.uci_server` expone **nuestro** motor como UCI, así que el agente RL se prueba en Arena o CuteChess y en el overlay sin cambiar código.
- **Visión independiente de la plataforma.** No hay nada específico de Lichess ni de Chess.com. La calibración encuentra el tablero por su patrón de cuadrícula y aprende el tema de piezas y casillas desde la posición inicial. Funciona igual en Lichess, Chess.com, Chess24, GUIs de escritorio o el tablero demo. Para cambiar de plataforma o de tema basta con recalibrar.
- **La clasificación en vivo no gasta llamadas extra al motor.** Para sugerir ya se analiza cada posición con multipv 2. La jugada N se clasifica comparando el análisis de antes (mejor jugada y alternativa) con el de después (evaluación de lo jugado).
- **Captura sin realimentación.** En Windows el overlay usa `WDA_EXCLUDEFROMCAPTURE`, así la flecha no ensucia la visión. Para grabar con OBS o Zoom existe `--show-in-capture`.

## 3. Clasificación de jugadas (11 categorías + Engañosa)

Sigue el modelo de **puntos esperados** de Chess.com (Classification V2). La probabilidad de ganar se calcula con el modelo WDL de Lichess sobre la evaluación del motor.

| Categoría | Regla implementada (`review/classify.py`) |
|---|---|
| Mejor | Es la jugada del motor (pérdida 0) o da mate |
| Excelente / Buena / Imprecisión / Error / Error grave | Pérdida de puntos esperados ≤0.02 / ≤0.05 / ≤0.10 / ≤0.20 / >0.20 |
| Libro | Está en el libro de aperturas (Polyglot en `books/*.bin`, o el repertorio incluido) |
| Forzada | Única jugada legal |
| Brillante | Sacrificio de pieza (SEE) que es mejor o casi mejor, la posición queda ≥0.5 y la alternativa no ganaba ya (<0.90) |
| Genial | Casi mejor y la única buena (la 2ª opción pierde ≥0.15), o castiga un error rival y convierte a ganador |
| Omisión | El rival cometió Error o Error grave, había ventaja decisiva (≥0.75) y quedas por debajo de 0.65 |
| **Engañosa** | Buena o Imprecisión que es sacrificio, horquilla o amenaza de mate. El rival queda con una sola respuesta buena y la mejor jugada no es del mismo tipo. Retiradas y recapturas simples no cuentan |

El **profesor** (`review/coach.py`) redacta cada comentario con reglas: pérdida de %, mejor jugada y línea, piezas colgando (SEE), mates permitidos, horquillas. Es determinista y reproducible en la defensa. Al final de la partida, `GameReview` calcula la precisión por bando (fórmula de Lichess), el conteo por categoría, los momentos clave con diagrama, la fase más débil y consejos. Genera un HTML autocontenido y un PGN con NAGs (`!!`, `!`, `!?`, `?!`, `?`, `??`).

## 4. Agente RL: enfoque realista

Entrenar desde cero al estilo AlphaZero cuesta millones de partidas. No es viable en 4 semanas ni con una 3090. RLC (Q-learning tabular) sirve como lectura didáctica, pero no escala al ajedrez completo.

**Recomendación: pipeline híbrido "destilación → MCTS → afinado RL".**
1. **Red policy-value pequeña** (ResNet de 6 a 10 bloques y 64 a 128 filtros, entrada de 18 a 20 planos 8x8, salida de 1858 movimientos + valor). Se entrena en la 3090 en horas.
2. **Destilación supervisada** desde partidas de Lichess (base de datos abierta), con objetivo de política = jugada humana o de Stockfish, y objetivo de valor = evaluación de Stockfish convertida a WDL. Da una red decente desde el día 1.
3. **MCTS (PUCT)** sobre la red: es lo que la convierte en "agente". Se ajustan las simulaciones por jugada según el tiempo.
4. **Afinado por self-play** (la parte de RL): unas miles de partidas generando objetivos de MCTS (como AlphaZero, pero partiendo de la red destilada). Se mide el Elo antes y después contra Stockfish con niveles limitados (`UCI_Elo`) para demostrar que el RL aporta.
5. **Exportar a ONNX**, servirlo con `onnxruntime` detrás de `Engine` y exponerlo con `uci_server`. Es el mismo .onnx que luego corre en Android.

**Implementado** en `chess_overlay/rl/`: `encoding` (18 planos, política 64×64 orientada al bando que mueve), `model` (ResNet de 8 bloques × 96 filtros con squeeze-excitation, 9,85 M parámetros), `mcts` (PUCT por lotes con pérdida virtual), `datagen` (Stockfish multipv-4 → objetivos de política suaves y valor WDL), `train` (AdamW + OneCycle + precisión mixta), `selfplay` (objetivos = visitas de MCTS, valor = mezcla de resultado y Q), `evaluate` (Elo por máxima verosimilitud contra `UCI_Elo`), `progress` (curva de Elo) y `agent` (motor ONNX para la app).

Así el RL es real y medible (curva de Elo por iteración de self-play), y el overlay nunca depende de él para funcionar, porque Stockfish queda como baseline intercambiable.

## 5. Hoja de ruta

| Semana | Entregable | Hito verificable |
|---|---|---|
| **1 (hecha)** | Captura, visión por plantillas, tracker, motores (Stockfish/minimax/UCI propio), overlay, clasificación en vivo, reporte profesor | `pytest` en verde. Demo en el tablero local y en 1 o 2 sitios reales |
| 2 | Robustez multiplataforma: recalibración rápida, tableros girados, animaciones, flechas de usuario, varios monitores y DPI. Dataset de casillas etiquetadas automáticamente con el tracker | FEN correcto en ≥98 % de las capturas en Lichess, Chess.com y el tablero local. Latencia < 500 ms |
| 3 | CNN de casillas en ONNX (sustituye las plantillas sin calibrar). Red policy-value destilada y MCTS | El agente propio juega por UCI y gana al minimax |
| 4 | Self-play de afinado, curva de Elo, prototipo Android (captura + ONNX + overlay) y preparación de la demo | Gráfico de Elo y demo en vivo de punta a punta |
