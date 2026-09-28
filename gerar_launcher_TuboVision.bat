@echo off
title Gerar Abrir_TuboVision.exe corrigido
cd /d "%~dp0"

echo ==========================================
echo Gerando Abrir_TuboVision.exe corrigido
echo ==========================================

python -m pip install --upgrade pyinstaller

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

python -m PyInstaller --onefile --noconsole --name Abrir_TuboVision Abrir_TuboVision_CORRIGIDO.py

echo.
echo Executavel gerado em:
echo dist\Abrir_TuboVision.exe
echo.
pause
