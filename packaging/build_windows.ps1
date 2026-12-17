# Construye el instalador de Windows: ejecutable (PyInstaller) + instalador (Inno Setup 6).
# Requisitos: el .venv del proyecto con pyinstaller, engines_bin\stockfish.exe y models\chesslens_best.onnx.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
& $py -m PyInstaller packaging\run_chesslens.py --name ChessLens --noconfirm --windowed --clean `
    --icon "$root\assets\chesslens.ico" --distpath build\dist --workpath build\work --specpath build `
    --add-data "$root\assets;assets" --add-data "$root\models\chesslens_best.onnx;models" `
    --add-binary "$root\engines_bin\stockfish.exe;engines_bin" `
    --exclude-module torch --exclude-module torchvision --exclude-module onnx --exclude-module onnxscript `
    --exclude-module onnx_ir --exclude-module matplotlib --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtPdf --exclude-module tkinter `
    --exclude-module pytest --collect-submodules chess_overlay
# Archivos que la app no usa (video de OpenCV, OpenGL por software)
Remove-Item build\dist\ChessLens\_internal\cv2\opencv_videoio_ffmpeg*.dll, build\dist\ChessLens\_internal\PySide6\opengl32sw.dll -ErrorAction SilentlyContinue
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
& $iscc packaging\chesslens.iss
