# Tubovision Capilar

Sistema de inspeção de fibras capilares que combina visão computacional com IA (YOLO11), teste de vazão via comunicação serial, dashboard em tempo real e suporte a múltiplas instâncias simultâneas.

---

## Sumário

- [Visão Geral da Arquitetura](#visão-geral-da-arquitetura)
- [Serviços e Portas](#serviços-e-portas)
- [Estrutura de Pastas](#estrutura-de-pastas)
- [Banco de Dados](#banco-de-dados)
- [Endpoints HTTP](#endpoints-http)
- [WebSocket](#websocket)
- [Fluxo Completo de Inspeção](#fluxo-completo-de-inspeção)
- [Multi-instância (Multi-tenant)](#multi-instância-multi-tenant)
- [Variáveis de Ambiente](#variáveis-de-ambiente)
- [Como Executar](#como-executar)
- [Módulo de IA (ai_module)](#módulo-de-ia-ai_module)
- [Backend-Middleware e Comunicação Serial](#backend-middleware-e-comunicação-serial)
- [Evidências](#evidências)
- [Tecnologias](#tecnologias)

---

## Visão Geral da Arquitetura

```
┌──────────────────────────────────────────────────────────────────┐
│                        HOST WINDOWS                              │
│                                                                  │
│  ┌─────────────────────┐        ┌──────────────────────────┐    │
│  │  ai_module (Tkinter) │──POST──▶  API (Docker)            │    │
│  │  YOLO11 + câmera     │        │  FastAPI — porta 8000    │    │
│  │  run_tk_*.py         │        │  MySQL — porta 3307      │    │
│  └─────────────────────┘        │  Serve /evidencias       │    │
│                                 └──────────┬─────────────────    │
│  ┌─────────────────────┐                   │ WS / REST           │
│  │ backend-middleware  │◀──PATCH flow-result│                    │
│  │ FastAPI — porta 8001│        ┌──────────▼─────────────────    │
│  │ PySerial (COM/USB)  │──WS──▶  Frontend (Docker)          │    │
│  │ sem Docker          │        │  React/Vite — porta 5173  │    │
│  └─────────────────────┘        └───────────────────────────    │
│          ▲                                                        │
│          │ APROVADO / NG                                         │
│  ┌───────┴───────┐                                               │
│  │ Dispositivo   │                                               │
│  │ Serial (COM9) │                                               │
│  └───────────────┘                                               │
└──────────────────────────────────────────────────────────────────┘
```

**Resumo do fluxo:**

1. O `ai_module` captura frames da câmera, processa com YOLO11 e envia o resultado visual via `POST /api/inspections` para a API principal.
2. A API armazena no MySQL e envia broadcast do resultado via WebSocket para o Frontend.
3. O dispositivo serial (balança/vazão) reporta o resultado para o `backend-middleware`.
4. O `backend-middleware` chama `PATCH /api/inspections/flow-result` na API principal para associar o resultado de vazão à inspeção visual correspondente (ordem FIFO).
5. O Frontend consolida ambos os resultados — uma peça só é contada como **aprovada** quando passou tanto na inspeção visual quanto no teste de vazão.

---

## Serviços e Portas

| Serviço | Porta (host) | Porta (container) | Execução | Descrição |
|---------|-------------|-------------------|----------|-----------|
| **API** | `8000` | `8000` | Docker | FastAPI — REST + WebSocket + serve evidências |
| **MySQL** | `3307` | `3306` | Docker | Banco de dados principal |
| **Frontend** | `5173` | `5173` | Docker | Interface React/Vite em tempo real |
| **Dashboard** | `8082` | `5173` | Docker | Dashboard estático (Chart.js) |
| **backend-middleware** | `8001` | — | Nativo (host) | Comunicação serial, timer de vazão, WS |
| **ai_module** | — | — | Nativo (host) | Interface Tkinter + YOLO, sem porta HTTP |

> **Por que o `backend-middleware` não roda em Docker?**
> Ele precisa acessar a porta serial (COM/USB) do hardware físico (pedal, balança de vazão). Virtualizar a porta serial dentro de um container no Windows é instável; por isso ele é sempre executado diretamente no host.

---

## Estrutura de Pastas

```
tubo-vision-capilar/
│
├── docker-compose.yml           # Orquestração dos containers
├── best.pt                      # Modelo YOLO11 principal
├── best-1.pt                    # Modelo YOLO11 alternativo
├── run_tk.py                    # Launcher genérico da UI
├── run_tk_testedash.py          # Launcher para instância "19a46f23"
├── run_tk_testeheloisa.py       # Launcher para outra instância
│
├── api/                         # Serviço FastAPI principal (porta 8000)
│   ├── app/
│   │   ├── main.py              # Inicialização: CORS, StaticFiles, routers
│   │   ├── routes.py            # Rotas REST (/api/*)
│   │   ├── ws_routes.py         # Rotas WebSocket (/ws/{instance_id})
│   │   ├── models.py            # Modelo SQLAlchemy (tabela inspections)
│   │   ├── schemas.py           # Schemas Pydantic (In/Out/FlowResultUpdate)
│   │   ├── db.py                # Engine + sessão do SQLAlchemy
│   │   ├── config.py            # Leitura de variáveis de ambiente
│   │   ├── init_db.py           # Criação das tabelas na inicialização
│   │   ├── ws_manager.py        # Gerenciamento de salas WebSocket
│   │   └── forward_to_backend_middleware.py
│   ├── .env
│   ├── requirements.txt
│   └── Dockerfile
│
├── backend-middleware/          # Middleware serial (porta 8001, host)
│   ├── main.py                  # FastAPI + WebSocket server
│   ├── config.py                # Settings via pydantic-settings
│   ├── database.py              # Setup SQLite local
│   ├── ws_broadcast.py          # Broadcast de eventos WebSocket
│   ├── controllers/
│   │   ├── capilar_result_controller.py
│   │   └── serial_controller.py  # Leitura serial + PATCH flow-result
│   ├── services/
│   ├── dao/
│   ├── models/
│   ├── current_instance.txt     # (runtime) ID da instância ativa
│   ├── .env
│   └── requirements.txt
│
├── ai_module/                   # Módulo de IA + UI Tkinter
│   ├── inspector.py             # YOLO11 + decisão + POST à API
│   ├── ui_tk.py                 # Interface gráfica Tkinter
│   ├── config_manager.py        # Load/save de configurações
│   ├── new_config_window.py     # Janela para criar nova instância
│   ├── config_window.py         # Editor de configurações
│   ├── camera_utils.py          # Detecção de câmeras
│   ├── source_detector.py       # Detecção de webcams/RTSP
│   ├── run_online.py            # CLI para câmera ao vivo
│   ├── run_offline.py           # CLI para vídeo offline
│   ├── config.yaml              # Configuração padrão (template)
│   ├── configs/                 # YAMLs por instância
│   └── requirements.txt
│
├── frontend/                    # Interface web React (porta 5173)
│   ├── src/
│   │   ├── App.tsx
│   │   ├── pages/
│   │   │   ├── Index.tsx        # Monitor em tempo real
│   │   │   ├── Dashboard.tsx    # Estatísticas por instância
│   │   │   ├── Evidence.tsx     # Galeria de evidências
│   │   │   └── Settings.tsx     # Configurações
│   │   ├── components/
│   │   │   ├── dashboard/
│   │   │   │   └── StatsPanel.tsx
│   │   │   └── Sidebar.tsx
│   │   ├── contexts/
│   │   │   └── InspectionsContext.tsx
│   │   ├── api/
│   │   │   └── api.ts
│   │   └── types/
│   │       └── quality.ts
│   └── Dockerfile.dev
│
├── dashboard/                   # Dashboard estático Chart.js (porta 8082)
│
└── evidencias/                  # Imagens salvas pelo ai_module
    ├── ok/
    └── ng/
```

---

## Banco de Dados

**Banco:** `capilar_inspecao` (MySQL 8.0)
**Porta host:** `3307` | **Usuário:** `capilar` | **Senha:** `capilar123`

### Tabela `inspections`

| Coluna | Tipo | Nullable | Descrição |
|--------|------|----------|-----------|
| `id` | INT AUTO_INCREMENT | NOT NULL | Chave primária |
| `item_id` | VARCHAR(64) | NOT NULL | Identificador único da peça |
| `track_id` | VARCHAR(64) | NULL | ID de rastreamento (ByteTrack) |
| `timestamp_fim` | DATETIME | NOT NULL | Horário da inspeção visual |
| `turno` | VARCHAR(16) | NOT NULL | Turno de produção (ex: `"1"`, `"2"`) |
| `resultado` | VARCHAR(16) | NOT NULL | Resultado visual: `APROVADO` ou `REPROVADO` |
| `confidence` | FLOAT | NULL | Confiança do modelo YOLO (0.0–1.0) |
| `motivos_json` | TEXT | NULL | JSON com lista de motivos de reprovação |
| `model_version` | VARCHAR(64) | NULL | Versão do modelo utilizado |
| `evidence_path` | TEXT | NULL | Caminho relativo para a imagem de evidência |
| `source_mode` | VARCHAR(16) | NOT NULL | `ONLINE` ou `OFFLINE` |
| `image_data` | TEXT | NULL | Imagem em base64 (opcional) |
| `instance_id` | VARCHAR(64) | NOT NULL | ID da instância (multi-tenant) |
| `flow_result` | VARCHAR(16) | NULL | Resultado da vazão (ver abaixo) |
| `created_at` | DATETIME | NOT NULL | Timestamp de criação |

### Lógica do campo `flow_result`

| Valor | Significado |
|-------|-------------|
| `NULL` | Inspeção visual concluída, aguardando teste de vazão |
| `'APROVADO'` | Passou em ambos (visual + vazão) — aprovado final |
| `'REPROVADO'` | Passou na visual, mas reprovou na vazão |

Quando `resultado = 'REPROVADO'` e `flow_result = NULL`, a peça foi reprovada na visão e não chegou ao teste de vazão.

---

## Endpoints HTTP

### API Principal — http://localhost:8000

| Método | Endpoint | Descrição |
|--------|----------|-----------|
| `GET` | `/api/health` | Verificação de saúde |
| `GET` | `/api/inspections` | Lista as últimas 500 inspeções (`?instance_id=` filtra por instância) |
| `POST` | `/api/inspections` | Cria inspeção visual (`?instance_id=default`) |
| `PATCH` | `/api/inspections/flow-result` | Vincula resultado de vazão à inspeção mais antiga sem resultado (FIFO) |
| `GET` | `/api/dashboard/summary` | Resumo diário (`?date=YYYY-MM-DD&turno=1&instance_id=`) |
| `GET` | `/api/dashboard/hourly` | Estatísticas por hora (`?date=YYYY-MM-DD&turno=1&instance_id=`) |
| `GET` | `/api/instances` | Lista instâncias com dados no banco |
| `GET` | `/api/active-instances` | Alias para `/api/instances` |
| `GET` | `/evidencias/{path}` | Serve imagens de evidência (StaticFiles) |
| `GET` | `/docs` | Swagger UI interativo |

#### POST `/api/inspections` — payload

```json
{
  "item_id": "ITEM-001",
  "track_id": "track_42",
  "timestamp_fim": "2026-03-03T10:00:00",
  "turno": "1",
  "resultado": "APROVADO",
  "confidence": 0.95,
  "motivos": [],
  "model_version": "best.pt",
  "evidence_path": "./evidencias/ok/item001.jpg",
  "source_mode": "ONLINE",
  "instance_id": "19a46f23"
}
```

#### PATCH `/api/inspections/flow-result` — payload

```json
{
  "resultado": "APROVADO",
  "turno": "1",
  "instance_id": "19a46f23"
}
```

> **Lógica FIFO:** O PATCH busca a inspeção visual mais **antiga** com `flow_result = NULL` (`ORDER BY timestamp_fim ASC`). Na esteira, o teste de vazão chega na mesma ordem em que as peças passaram pela câmera.

### Backend-Middleware — http://localhost:8001

| Método | Endpoint | Descrição |
|--------|----------|-----------|
| `GET` | `/health` | Verificação de saúde |
| `GET` | `/ws-info` | Info sobre WebSocket |
| `GET` | `/api/capilar-results` | Lista todos os resultados |
| `POST` | `/api/capilar-results` | Cria resultado + inicia timer |
| `GET` | `/api/capilar-results/evidence-summary` | Contagem de imagens ok/ng |
| `GET` | `/api/serial/ports` | Lista portas seriais disponíveis |
| `POST` | `/api/serial/connect` | Conecta à porta serial |
| `POST` | `/api/serial/disconnect` | Desconecta da serial |
| `GET` | `/api/serial/status` | Status da conexão serial |
| `GET` | `/api/serial/read` | Lê dados da serial (`?timeout=1.0`) |
| `POST` | `/api/serial/pedal/start` | Registra acionamento manual do pedal |

---

## WebSocket

### API Principal — ws://localhost:8000/ws/{instance_id}

Cada instância tem sua própria sala. O Frontend se conecta ao WS da instância monitorada.

**Mensagem de nova inspeção:**
```json
{
  "type": "new_inspection",
  "id": 123,
  "item_id": "ITEM-001",
  "resultado": "APROVADO",
  "confidence": 0.95,
  "timestamp_fim": "2026-03-03T10:00:00",
  "instance_id": "19a46f23",
  "evidence_path": "./evidencias/ok/item001.jpg"
}
```

### Backend-Middleware — ws://localhost:8001/ws/capilar-results

| Tipo de Evento | Payload | Descrição |
|----------------|---------|-----------|
| `flow_timer:start` | `{}` | Timer de vazão iniciado |
| `flow_timer:stop` | `{result_id, elapsed_seconds, status, valor}` | Timer encerrado com resultado |
| `pedal:start` | `{equipamento, source, timestamp, raw}` | Dispositivo acionado |
| `evidence_folders:update` | `{ok, ng, ok_files, ng_files, base_path}` | Contagem de evidências atualizada |

---

## Fluxo Completo de Inspeção

```
Câmera → YOLO11 (ai_module)
  │
  │  POST /api/inspections
  ▼
API Principal (porta 8000)
  │  salva MySQL: flow_result = NULL
  │  WS broadcast → Frontend
  ▼
Frontend atualiza contadores
  │
  │  (peça continua pela esteira)
  ▼
Dispositivo Serial → backend-middleware (porta 8001)
  │  registra no SQLite
  │  emite WS: flow_timer:stop
  │
  │  lê current_instance.txt → instance_id = "19a46f23"
  │  PATCH /api/inspections/flow-result
  │  {resultado: "APROVADO", instance_id: "19a46f23"}
  ▼
API Principal
  │  busca inspeção mais ANTIGA sem flow_result (FIFO)
  │  atualiza flow_result = "APROVADO" ou "REPROVADO"
  ▼
Frontend (StatsPanel)
  │  capilarApproved += 1  (se APROVADO)
  │  capilarRejected += 1  (se REPROVADO)
  ▼
Resultado final exibido
```

### Regras de contagem no StatsPanel

| Contador | Cálculo |
|----------|---------|
| `capilarApproved` | Peças com `flow_result = 'APROVADO'` (passou em AMBOS os testes) |
| `capilarRejected` | Reprovadas na visual (`resultado = REPROVADO`) + aprovadas na visual mas reprovadas na vazão (`flow_result = REPROVADO`) |

---

## Multi-instância (Multi-tenant)

O sistema suporta múltiplas linhas de inspeção simultâneas. Cada linha tem um `instance_id` único.

### Como funciona

1. Na UI Tkinter, clique em **"Criar Configuração"** (abre `new_config_window.py`)
2. Um arquivo `ai_module/configs/<nome>.yaml` é criado com `instance_id` gerado automaticamente
3. Um arquivo `run_tk_<nome>.py` é gerado na raiz para iniciar aquela instância
4. Ao iniciar o launcher, ele escreve o `instance_id` em `backend-middleware/current_instance.txt`
5. A API filtra dados por `instance_id` em todos os endpoints
6. O WebSocket usa o `instance_id` como identificador de sala

### Arquivo `current_instance.txt`

Localizado em `backend-middleware/current_instance.txt`. Contém apenas o `instance_id` da instância ativa (ex: `19a46f23`).

O `serial_controller.py` lê este arquivo antes de chamar `PATCH /api/inspections/flow-result` para garantir que o resultado de vazão seja associado à câmera correta.

### Configuração YAML por instância

```yaml
# ai_module/configs/minha-linha.yaml
instance_id: "19a46f23"
instance_name: "Linha 1"
mode: "ONLINE"
source: 0
api_url: "http://localhost:8000/api/inspections"
turno: "1"
model_path: "best.pt"
```

---

## Variáveis de Ambiente

### api/.env

```env
DB_HOST=localhost
DB_PORT=3306
DB_USER=capilar
DB_PASSWORD=capilar123
DB_NAME=capilar_inspecao
DB_ECHO=false
TIMEZONE=America/Manaus
EVIDENCE_PATH=./evidencias
BACKEND_MIDDLEWARE_URL=http://localhost:8001
```

### backend-middleware/.env

```env
MAIN_API_URL=http://localhost:8000
SERIAL_PORT=COM9
SERIAL_BAUDRATE=115200
SERIAL_AUTOCONNECT=true
TIMEZONE=America/Manaus
```

### frontend (Docker — variáveis passadas via docker-compose.yml)

```env
VITE_MAIN_API_URL=http://localhost:8000
VITE_API_URL=/api
VITE_API_PROXY_TARGET=http://capilar-backend-middleware:8001
VITE_WS_PROXY_TARGET=ws://capilar-backend-middleware:8001
CHOKIDAR_USEPOLLING=1
```

---

## Como Executar

### 1. Containers Docker (API + Frontend + MySQL + Dashboard)

```bash
cd tubo-vision-capilar
docker compose up -d --build
```

URLs de acesso:

| Serviço | URL |
|---------|-----|
| Frontend React | http://localhost:5173 |
| API Swagger | http://localhost:8000/docs |
| Dashboard | http://localhost:8082 |
| MySQL (Workbench) | `localhost:3307` — user: `capilar` / senha: `capilar123` |

Para ver logs:
```bash
docker compose logs -f api
docker compose logs -f frontend
```

### 2. backend-middleware (Sempre no Host)

```bash
cd backend-middleware

# Criar e ativar venv
python -m venv .venv
.venv\Scripts\activate       # Windows
# source .venv/bin/activate  # Linux/Mac

pip install -r requirements.txt

# Configurar .env com a porta serial correta (ex: COM9)
uvicorn main:app --host 0.0.0.0 --port 8001 --reload
```

### 3. ai_module — Módulo de Inspeção com Câmera

```bash
cd ..  # raiz do projeto

# Ativar venv do ai_module
cd ai_module
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
cd ..

# Iniciar uma instância específica (recomendado)
python run_tk_testedash.py

# Ou o launcher genérico (escolhe instância pela UI)
python run_tk.py
```

### Migration do banco (se a tabela não existir)

```bash
docker exec -it capilar-api python -m app.init_db
```

---

## Módulo de IA (ai_module)

### Pipeline de processamento

```
Fonte de vídeo (câmera/arquivo)
  → ROI crop
  → YOLO11 segmentation (best.pt)
  → ByteTrack (rastreamento entre frames)
  → Decisão por votação ou modo SINGLE
  → Salva imagem de evidência (ok/ ou ng/)
  → POST /api/inspections
  → UI Tkinter exibe resultado
```

### Principais parâmetros do config.yaml

```yaml
mode: "ONLINE"                   # ONLINE (câmera) ou OFFLINE (arquivo)
source: 0                        # Índice da webcam ou caminho do arquivo
api_url: "http://localhost:8000/api/inspections"
turno: "1"
pixel_para_mm: 0.21              # Calibração: pixels → milímetros
model_path: "best.pt"

# Modelo
conf: 0.45                       # Threshold de confiança
iou: 0.45                        # Threshold IOU (NMS)
max_missing_frames: 25           # Frames sem detecção antes de encerrar track

# Região de Interesse
roi:
  x1: 220
  y1: 10
  x2: 480
  y2: 1070

# Decisão
decision_mode: "SINGLE"
ok_conf_threshold: 0.75

# Evidências
evidence:
  save: true
  max_images_per_item: 6
  base_dir: "./evidencias"

# Display
display:
  fullscreen: false
  scale: 1.0
  show_fps: true
  banner_seconds: 2.0
```

### Launchers (run_tk_*.py)

Cada arquivo `run_tk_<nome>.py` na raiz do projeto é um launcher para uma instância específica. Ele:

1. Carrega a configuração YAML da instância
2. Inicializa o modelo YOLO11
3. Abre a janela Tkinter
4. Escreve o `instance_id` em `backend-middleware/current_instance.txt`

Para criar um novo launcher: use o botão **"Criar Configuração"** na UI Tkinter.

---

## Backend-Middleware e Comunicação Serial

### Protocolos aceitos pela serial

| Mensagem recebida | Interpretação |
|-------------------|---------------|
| `START` | Início do ciclo (pedal acionado) |
| `APROVADO 11234` | Aprovado com valor 11234 |
| `ok,11234` | Formato alternativo OK |
| `NG:10001` | Reprovado com valor 10001 |
| `REPROVADO` | Reprovado sem valor numérico |

### Fluxo após leitura serial

```
serial_controller.py lê "APROVADO 11234"
  ├── salva no SQLite local
  ├── emite WS: flow_timer:stop {status: "OK", valor: 11234}
  └── lê current_instance.txt → "19a46f23"
      PATCH http://localhost:8000/api/inspections/flow-result
      {"resultado": "APROVADO", "turno": "1", "instance_id": "19a46f23"}
```

### Configuração da porta serial

Edite `backend-middleware/.env`:

```env
SERIAL_PORT=COM9          # Windows: COM1, COM9, etc.
                          # Linux:   /dev/ttyUSB0, /dev/ttyACM0
SERIAL_BAUDRATE=115200
SERIAL_AUTOCONNECT=true
```

---

## Evidências

O `ai_module` salva imagens em:

```
evidencias/
├── ok/                        # Aprovadas na inspeção visual
│   └── 2026-03-03/
│       └── turno_1/
│           └── item001_20260303_100000.jpg
└── ng/                        # Reprovadas na inspeção visual
    └── 2026-03-03/
        └── turno_1/
            └── item002_20260303_100100.jpg
```

**Acesso via API (porta 8000):**

```
http://localhost:8000/evidencias/<caminho-relativo>
```

A API serve as imagens via StaticFiles (FastAPI) no volume Docker `./evidencias:/app/evidencias`. Isso garante que as imagens estejam disponíveis mesmo quando o `backend-middleware` não está rodando.

O Frontend usa `VITE_MAIN_API_URL` (porta 8000) para construir as URLs das imagens.

---

## Tecnologias

| Camada | Tecnologia |
|--------|-----------|
| Visão Computacional | Ultralytics YOLO11, OpenCV |
| Rastreamento | ByteTrack (via Ultralytics) |
| API Backend | FastAPI 0.115+, Uvicorn, SQLAlchemy 2.0 |
| Banco de Dados | MySQL 8.0 (principal), SQLite (middleware) |
| Driver MySQL | PyMySQL |
| Comunicação Serial | PySerial 3.5 |
| Frontend | React 18, TypeScript, Vite |
| Estilização | Tailwind CSS |
| WebSocket | FastAPI WebSocket (nativo Starlette) |
| Containerização | Docker, Docker Compose |
| Interface Desktop | Tkinter (Python stdlib) |
| Configuração | PyYAML, python-dotenv, pydantic-settings |




pip install pygrabber