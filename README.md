# Overlay de ajedrez con IA (proyecto académico)

Captura la pantalla, reconoce el tablero de **cualquier plataforma** (Lichess, Chess.com, apps de escritorio o el tablero demo), consulta un motor intercambiable y dibuja encima:

- la **flecha de la jugada sugerida** y la barra de evaluación,
- la **clasificación en vivo** de la última jugada (Brillante, Genial, Mejor, Excelente, Buena, **Engañosa**, Libro, Forzada, Imprecisión, Error, Omisión, Error grave),
- el **comentario del profesor** y, al final, un **análisis post-partida** en HTML con un PGN anotado.

El diseño está en [ARCHITECTURE.md](ARCHITECTURE.md). Uso previsto: demo en vivo entre dos cuentas propias, con permiso.

## Instalación (Windows, Python 3.12)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Stockfish es opcional pero recomendado. Sin él se usa el motor `minimax` incluido, que es más débil.

```powershell
winget install stockfish
```

También puedes copiar `stockfish*.exe` en `engines_bin\`.

## Uso con botones (recomendado)

Haz doble clic en **`Overlay Ajedrez.bat`**. Se abre una ventana con los pasos:

1. **Seleccionar región…**: elige la pantalla y arrastra un recuadro alrededor del tablero. El programa solo mira dentro de ese recuadro, así que el resto de la pantalla no lo distrae.
2. **Calibrar**: con la posición inicial a la vista. Muestra una miniatura con la cuadrícula para comprobar que calza.
3. **▶ Iniciar / ■ Detener**: overlay en vivo. Puedes elegir el motor, los milisegundos por jugada, mostrar u ocultar la flecha y la clasificación, y si el overlay debe salir en OBS o Zoom.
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

`--engine auto | stockfish | minimax | uci:"<comando>"`. El agente RL propio se expone como motor UCI:

```powershell
.\.venv\Scripts\python.exe -m chess_overlay.engines.uci_server --engine minimax
```

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Las pruebas cubren visión en 3 temas y en ambas orientaciones, el tablero demo real, los motores (incluido el agente vía UCI), los motivos tácticos, la clasificación y un pipeline de punta a punta con reporte.
