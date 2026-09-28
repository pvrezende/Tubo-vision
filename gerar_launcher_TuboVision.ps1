Set-Location -Path $PSScriptRoot

Write-Host "=========================================="
Write-Host "Gerando Abrir_TuboVision.exe corrigido"
Write-Host "=========================================="

python -m pip install --upgrade pyinstaller

if (Test-Path build) { Remove-Item -Recurse -Force build }
if (Test-Path dist) { Remove-Item -Recurse -Force dist }

python -m PyInstaller --onefile --noconsole --name Abrir_TuboVision Abrir_TuboVision_CORRIGIDO.py

Write-Host ""
Write-Host "Executavel gerado em:"
Write-Host "dist\Abrir_TuboVision.exe"
Read-Host "Pressione ENTER para finalizar"
