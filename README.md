🚀 TuboVision - Guia Completo para Ligar o Sistema

Este guia contém todos os passos necessários para iniciar o sistema completo após ligar o computador.

📁 1. Entrar no Projeto
cd "CAMINHO_ONDE_VOCE_CLONOU\tubo-vision-capilar"

Exemplo recomendado:
cd C:\dev\tubo-vision-capilar

🧠 2. Ativar Ambiente Virtual (.venv)
.\.venv\Scripts\Activate.ps1

Se não existir:
python -m venv .venv
.\.venv\Scripts\Activate.ps1

📦 3. Instalar Dependências
cd ai_module
pip install -r requirements.txt

Caso dê erro:
pip install pillow opencv-python numpy requests pyyaml

🤖 4. Rodar Sistema de Visão (IA)
cd ai_module
python run_app.py

🖥️ 5. Rodar API
cd CAMINHO_DO_PROJETO\tubo-vision-capilar\api
.\.venv\Scripts\Activate.ps1
uvicorn main:app --reload --port 8000

🔄 6. Rodar Middleware
cd CAMINHO_DO_PROJETO\tubo-vision-capilar\backend-middleware
uvicorn main:app --reload --port 8001

📊 7. Rodar Dashboard
docker compose up -d --build

Dashboard:
http://localhost:8082

⚡ MODO RÁPIDO

Terminal 1:
cd tubo-vision-capilar
.\.venv\Scripts\Activate.ps1
cd ai_module
python run_app.py

Terminal 2:
cd tubo-vision-capilar\api
.\.venv\Scripts\Activate.ps1
uvicorn main:app --reload --port 8000

Terminal 3:
cd tubo-vision-capilar\backend-middleware
uvicorn main:app --reload --port 8001

Terminal 4:
docker compose up -d

PROBLEMAS COMUNS

run_app.py não encontrado → entrar em ai_module
No module named PIL → pip install pillow
API não responde → verificar http://localhost:8000/health
Dashboard não atualiza → API ou Middleware não estão rodando

GERAR REQUIREMENTS
pip freeze > requirements.txt

MODO AUTOMÁTICO (.bat)

@echo off
echo Iniciando TuboVision...

cd /d "%~dp0"

start cmd /k ".venv\Scripts\activate && cd ai_module && python run_app.py"
start cmd /k ".venv\Scripts\activate && cd api && uvicorn main:app --port 8000"
start cmd /k "cd backend-middleware && uvicorn main:app --port 8001"
start cmd /k "docker compose up -d"

echo Sistema iniciado!
pause

RESULTADO FINAL

Sistema completo rodando com:
- Inspeção automática
- API ativa
- Middleware FIFO
- Dashboard em tempo real
