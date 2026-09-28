# Execute este arquivo na raiz do projeto tubo-vision-capilar
# Ele gera o novo executavel Abrir_TuboVision.exe

$ErrorActionPreference = "Stop"

Write-Host "Entrando na raiz do projeto..." -ForegroundColor Cyan
Set-Location -Path $PSScriptRoot

Write-Host "Instalando/validando PyInstaller..." -ForegroundColor Cyan
python -m pip install pyinstaller

Write-Host "Limpando builds antigos..." -ForegroundColor Cyan
if (Test-Path "build") { Remove-Item "build" -Recurse -Force }
if (Test-Path "dist\Abrir_TuboVision.exe") { Remove-Item "dist\Abrir_TuboVision.exe" -Force }

Write-Host "Gerando Abrir_TuboVision.exe..." -ForegroundColor Cyan
pyinstaller .\Abrir_TuboVision.spec --clean --noconfirm

Write-Host "" 
Write-Host "Executavel gerado em: dist\Abrir_TuboVision.exe" -ForegroundColor Green
Write-Host "Copie esse arquivo para a Area de Trabalho ou mantenha na raiz do projeto." -ForegroundColor Green
