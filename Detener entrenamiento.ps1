# Detiene el entrenamiento del agente RL (el mejor modelo ya guardado se conserva).
$pidFile = Join-Path $PSScriptRoot 'models\entrenamiento.pid'
if (-not (Test-Path $pidFile)) { Write-Host 'No hay entrenamiento en curso.'; exit }
$id = Get-Content $pidFile
taskkill /T /F /PID $id | Out-Null
Remove-Item $pidFile
Write-Host "Entrenamiento detenido (PID $id). El mejor modelo sigue en models\chesslens_best.onnx"
