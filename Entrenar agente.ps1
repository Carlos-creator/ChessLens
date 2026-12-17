# Deja el agente RL de ChessLens entrenando solo en este PC (GPU), generación tras generación.
# Cada generación: partidas de self-play -> reentrenar -> medir Elo contra Stockfish limitado.
# Si la nueva es mejor, reemplaza models\chesslens_best.onnx. Progreso en models\entrenamiento.log
# y la curva en models\progreso.html. Para detenerlo: "Detener entrenamiento.ps1".
$root = $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
$pidFile = Join-Path $root 'models\entrenamiento.pid'
if (Test-Path $pidFile) {
    $old = Get-Process -Id (Get-Content $pidFile) -ErrorAction SilentlyContinue
    if ($old) { Write-Host "Ya hay un entrenamiento corriendo (PID $($old.Id))."; exit }
}
# Siguiente generación: una más que la última que existe
$last = Get-ChildItem (Join-Path $root 'models\ckpt') -Filter 'gen*.pt' |
    ForEach-Object { [int]($_.BaseName -replace 'gen', '') } | Sort-Object | Select-Object -Last 1
$start = $last + 1
$log = Join-Path $root 'models\entrenamiento.log'
$p = Start-Process -FilePath $py -ArgumentList '-u', '-m', 'chess_overlay.rl.loop', '--start', $start, '--iters', '1000' `
    -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError "$log.err" -PassThru
$p.Id | Set-Content $pidFile
Write-Host "Entrenamiento iniciado desde gen$start (PID $($p.Id)). Cada generación tarda ~45 min."
Write-Host "Progreso: models\entrenamiento.log y models\progreso.html"
