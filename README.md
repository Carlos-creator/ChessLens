# ChessLens: overlay de ajedrez con IA

Captura la pantalla, reconoce el tablero de **cualquier plataforma** (Lichess, Chess.com, apps de escritorio o el tablero demo), consulta un motor intercambiable y dibuja encima:

- la **flecha de la jugada sugerida** y la barra de evaluación,
- la **clasificación en vivo** de la última jugada (Brillante, Genial, Mejor, Excelente, Buena, **Engañosa**, Libro, Forzada, Imprecisión, Error, Omisión, Error grave),
- el **comentario del profesor** y, al final, un **análisis post-partida** en HTML con un PGN anotado.

Hay versión para **PC (Windows y Linux)** y para **Android**. El diseño está en [ARCHITECTURE.md](ARCHITECTURE.md).

## Instalar en Windows (recomendado)

Descarga **`ChessLens-3.3.0-Setup.exe`** desde [Releases](https://github.com/Carlos-creator/ChessLens/releases) y ábrelo. Trae todo incluido (Stockfish, el agente RL y Python), así que no hay que instalar nada más. Crea un acceso directo en el Escritorio.

Al abrir ChessLens por primera vez:

1. Abre tu partida en la posición inicial y pulsa **🔍 Detectar tablero automáticamente**. Busca el tablero en todas tus pantallas y lo calibra solo.
2. Pulsa **▶ Iniciar** y juega.

Si en plena partida la ventana se mueve o se tapa, ChessLens vuelve a encontrar el tablero solo y sigue la misma partida.

**Modo asistente:** en vez de la flecha, pide pistas con el botón **🔍 Pista** junto al tablero. La 1.ª vez marca la pieza que conviene mover (iluminada o encuadrada, a tu gusto) y la 2.ª muestra la jugada completa. Tus jugadas se siguen clasificando en vivo, y el análisis post-partida dice cuántas pistas usaste. Está en PC y en Android.

**Chess960:** reconoce la posición inicial de Fischer como partida nueva y sigue los enroques; el motor los sugiere y el análisis post-partida y el PGN quedan como Chess960. Para calibrar con una posición de 960 a la vista, ChessLens tiene que conocer ya las piezas de ese tablero (basta con haber calibrado una vez con una partida normal); si no, calibra primero con una partida normal.

**Si se pierde el tablero:** ChessLens guarda solo una captura de diagnóstico. Con **📤 Diagnóstico** (PC) o **Compartir diagnóstico** (Android) la puedes enviar para revisar qué pasó. También puedes pulsar **🔍 Volver a ubicar el tablero**.

Tus partidas y la calibración se guardan en `%LOCALAPPDATA%\ChessLens`.

## Instalar en Linux

Descarga **`ChessLens-3.3.0-linux-x86_64.tar.gz`** desde [Releases](https://github.com/Carlos-creator/ChessLens/releases), descomprímelo y ejecuta el instalador (no pide sudo):

```bash
tar -xzf ChessLens-3.3.0-linux-x86_64.tar.gz
./ChessLens/install.sh
```

Queda en `~/.local/opt/ChessLens`, con acceso en el menú y el comando `chesslens`. Trae Stockfish y el agente RL. Para desinstalar: `~/.local/opt/ChessLens/install.sh --uninstall`.

**Wayland (KDE, GNOME…):** la pantalla se captura con el portal del escritorio y PipeWire. La primera vez sale el diálogo para compartir pantalla: elige **tu monitor** (no "salida virtual" ni "región"). El permiso se recuerda; para volver a elegir, borra `portal_token.txt` de la carpeta de datos. Necesita GStreamer:

```bash
sudo apt install gstreamer1.0-tools gstreamer1.0-pipewire
```

Las ventanas se abren por XWayland para que el overlay quede encima y deje pasar los clics. En X11 se usa mss, como en Windows. Por ahora está probado con una sola pantalla y escala 100 %.

Tus partidas y la calibración se guardan en `~/.local/share/ChessLens`.

## Instalación desde el código (Windows, Python 3.12)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Stockfish es opcional pero recomendado. Sin él se usa el motor `minimax` incluido, que es más débil.

```powershell
winget install stockfish
```

También puedes copiar `stockfish*.exe` en `engines_bin\`.

En Linux es igual, con `python3 -m venv .venv`, `.venv/bin/pip install -r requirements.txt` y `sudo apt install stockfish` (o el binario oficial de Linux en `engines_bin/`). Se abre con `.venv/bin/python -m chess_overlay`.

## Uso con botones (recomendado)

Haz doble clic en **`Overlay Ajedrez.bat`**. Se abre una ventana con los pasos:

1. **🔍 Detectar tablero automáticamente**: con la posición inicial a la vista, encuentra y calibra el tablero solo. Si no lo encuentra, usa **Seleccionar región…** y **Calibrar** a mano. Se puede calibrar en la posición inicial o con la partida ya empezada: hasta unas 3 jugadas aprende las piezas de la pantalla; más avanzada usa piezas ya aprendidas o un juego base incluido, para no confundir piezas (p. ej. un caballo con una torre).
2. **▶ Iniciar / ■ Detener**: overlay en vivo. Puedes elegir el motor, la fuerza, mostrar u ocultar la flecha y la clasificación, la **flecha del rival** (naranja) y si el overlay debe salir en OBS o Zoom. Con **✨ Buscar brillantes**, en tu turno revisa más jugadas y, si hay un sacrificio que mantiene la ventaja (una Brillante, con el mismo criterio del análisis), lo marca con una flecha turquesa además de la mejor. Con **📌 Fijar encima**, la ventana de ChessLens queda siempre sobre el navegador, aunque hagas clic en el tablero para mover; si la ventana tapa el tablero, se corre sola a un lado.
3. **Velocidad**: la jugada del rival se detecta en ~0,1 s. El motor piensa aparte y se corta apenas cambia la posición; en el turno del rival hace un análisis corto y guarda el tiempo completo para tu turno. Se mide con `python -m tools.bench_latency`.
4. **Análisis post-partida**: abre el reporte del profesor en el navegador. Al terminar una partida se abre solo.
5. **Partidas pasadas**: cada partida se guarda jugada a jugada en `partidas\<fecha_hora>\` con un id que nunca se repite. Elige una de la lista y pulsa **Ver análisis**: si ya existe lo abre, y si no lo genera.

Si algo falla, el registro está en `calibration\overlay.log`.

## Uso por terminal

1. Abre la partida en cualquier plataforma con la **posición inicial** visible y calibra:
   ```powershell
   .\.venv\Scripts\python.exe -m chess_overlay calibrate
   ```
   Revisa `calibration\debug_grid.png`. Si el tablero no se detecta, indica la región a mano: `--region x,y,tamaño`.
2. Overlay en vivo:
   ```powershell
   .\.venv\Scripts\python.exe -m chess_overlay run --engine auto --movetime 300
   ```
   El panel de control tiene botones para pausar, empezar una nueva partida, generar el **análisis post-partida** y mostrar u ocultar la flecha o la clasificación.
3. Análisis de un PGN:
   ```powershell
   .\.venv\Scripts\python.exe -m chess_overlay review partida.pgn
   ```

Para cambiar de plataforma o de tema de piezas, vuelve a calibrar.

Tablero local para ensayar la demo (F gira, R reinicia, Z deshace):

```powershell
.\.venv\Scripts\python.exe tools\demo_board.py
```

Para grabar con OBS o Zoom, agrega `--show-in-capture`. Sin esa opción, el overlay se excluye de las capturas para no confundir a la visión.

## Motores

En la app, el selector **Motor** tiene tres opciones:

- **Stockfish (auto)**: el motor de referencia (baseline).
- **Agente RL (propio)**: nuestra red neuronal + búsqueda MCTS, en `models/chesslens_best.onnx`. Si falta el modelo, la opción aparece desactivada. Viene incluido en el instalador y en el APK; también se puede descargar suelto (`chesslens_best.onnx`, 1890 Elo) desde la release v3.2.2, o entrenarlo (ver abajo).
- **Minimax (respaldo)**: motor simple en Python, sin dependencias.

Por terminal: `--engine auto | stockfish | rl | rl:"ruta.onnx" | minimax | uci:"<comando>"`. Cualquier motor se puede exponer por UCI:

```powershell
.\.venv\Scripts\python.exe -m chess_overlay.engines.uci_server --engine rl
```

## Entrenar el agente RL

Necesita una GPU NVIDIA y Stockfish en `engines_bin/`:

```powershell
.\.venv\Scripts\pip.exe install -r requirements-rl.txt --index-url https://download.pytorch.org/whl/cu130 --extra-index-url https://pypi.org/simple
# 1. Destilación: posiciones etiquetadas por Stockfish
.\.venv\Scripts\python.exe -m chess_overlay.rl.datagen --positions 1000000 --workers 14
# 2. Generación 0: la red aprende a imitar a Stockfish
.\.venv\Scripts\python.exe -m chess_overlay.rl.train --data rl_data/distill --name gen0
# 3. Medir su Elo contra Stockfish limitado
.\.venv\Scripts\python.exe -m chess_overlay.rl.evaluate --model models/chesslens_gen0.onnx --label gen0
# 4. Aprendizaje por refuerzo: self-play y reentrenar desde la generación anterior
.\.venv\Scripts\python.exe -m chess_overlay.rl.selfplay --ckpt models/ckpt/gen0.pt --games 2000 --out rl_data/sp1
.\.venv\Scripts\python.exe -m chess_overlay.rl.train --data rl_data/distill rl_data/sp1 --init models/ckpt/gen0.pt --name gen1 --epochs 3
# 5. Página con la curva de Elo para la demo
.\.venv\Scripts\python.exe -m chess_overlay.rl.progress
```

Copia el mejor modelo como `models/chesslens_best.onnx` para que lo use la app.

Para dejarlo entrenando solo en el PC (self-play + Stockfish como maestro), ejecuta `Entrenar agente.ps1`; para pararlo, `Detener entrenamiento.ps1`. Se detiene solo al llegar a 2200 Elo o si pasan 4 generaciones sin mejorar. El progreso queda en `models/entrenamiento.log` y `models/progreso.html`.

## Android

La app Android (carpeta `android/`, Kotlin) hace lo mismo que la de PC: captura la pantalla con MediaProjection, lee el tablero de cualquier app de ajedrez, dibuja la flecha, la barra de evaluación y la clasificación en vivo en una capa flotante, y guarda cada partida con su análisis tipo profesor.

**Instalar:** descarga `ChessLens-3.3.0-arm64.apk` desde [Releases](https://github.com/Carlos-creator/ChessLens/releases), ábrelo en el teléfono y permite instalar apps de esa fuente.

**Usar:**
1. Elige el motor (Stockfish o Agente RL) y la fuerza, y pulsa **Iniciar overlay**. Activa «Mostrar sobre otras apps» si lo pide.
2. En la captura de pantalla elige **Pantalla completa** y acepta.
3. Abre tu app de ajedrez en la posición inicial. En el panel flotante pulsa **Tablero**, ajusta el recuadro (arrástralo, pellízcalo o usa las esquinas) y confirma con **✓**.
4. Pulsa **Iniciar** y juega. **Unirme** sigue una partida ya empezada, **Turno** corrige a quién le toca y **Análisis** abre el reporte. Con **—** el panel se reduce a una burbuja.
5. Si el tablero se mueve o cambia de tamaño en plena partida, la app lo vuelve a encontrar sola y sigue la misma partida.

En la pantalla principal puedes activar la **flecha del rival** (naranja), **importar** una partida (PGN, FEN o enlace de Lichess) y abrir **partidas célebres** con el análisis del profesor, igual que en PC.

**Compilar:** requiere JDK 17 y el Android SDK 34. Antes, copia `models/chesslens_best.onnx` a `android/app/src/main/assets/chesslens.onnx` y el binario oficial `stockfish-android-arm64-universal` de Stockfish 19 a `android/app/src/main/jniLibs/arm64-v8a/libstockfish.so` (ninguno va en git por su tamaño).

```powershell
cd android
.\gradlew.bat testDebugUnitTest assembleRelease
```

Stockfish es software libre bajo licencia GPLv3. El APK incluye el binario oficial sin modificar; su código fuente está en [official-stockfish/Stockfish](https://github.com/official-stockfish/Stockfish).

## Crear el instalador de Windows

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\packaging\build_windows.ps1
```

Necesita Inno Setup 6 (`winget install JRSoftware.InnoSetup`). El instalador queda en `build\installer\`.

## Crear el paquete de Linux

Con `engines_bin/stockfish` (el binario oficial de Linux) y `models/chesslens_best.onnx`:

```bash
.venv/bin/pip install pyinstaller
./packaging/build_linux.sh
```

El paquete queda en `build/ChessLens-<versión>-linux-x86_64.tar.gz`.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Las pruebas cubren visión en 3 temas y en ambas orientaciones, el tablero demo real, los motores (incluido el agente vía UCI), los motivos tácticos, la clasificación y un pipeline de punta a punta con reporte.
