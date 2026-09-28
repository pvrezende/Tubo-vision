# Backend Middleware (FastAPI)

**tubo-vision-capilar / backend-middleware**

Este serviço FastAPI atua como uma "camada de middleware" entre o frontend, o banco de dados e os dispositivos de inspeção capilar. Ele é responsável por:

- receber e persistir resultados de inspeção;
- gerenciar o timer de vazão (início/parada);
- integrar com pedaleira e balança via porta serial;
- emitir eventos em tempo real via WebSocket;
- fornecer acesso às evidências (imagens) gravadas em disco.

---

## 🚀 Visão geral rápida

- **Framework:** FastAPI + Uvicorn
- **Porta padrão:** `8001`
- **WebSocket de push:** `/ws/capilar-results`
- **Banco de dados:** SQLite (path configurável via `SQLITE_DB_PATH`)

### Principais responsabilidades
1. API de resultados capilar (`/api/capilar-results`).
2. Timer de vazão com eventos `flow_timer:start` / `flow_timer:stop`.
3. Integração serial com pedaleira/device (porta COM ou via HTTP).
4. Resumo das pastas `evidencias/ok` e `evidencias/ng`, além de servir os arquivos para debug.
5. Endpoints auxiliares de saúde e informações do WebSocket.

---

## 🛠️ Começando (desenvolvimento)

```bash
cd tubovision-capilar-system/backend-middleware
```

1. (opcional) crie/ative um virtualenv.
2. `pip install -r requirements.txt`
3. Rode o servidor de desenvolvimento:

```bash
uvicorn main:app --reload --port 8001
```

A documentação interativa fica disponível em `http://localhost:8001/docs` (Swagger) e `http://localhost:8001/redoc`.

---

## 📦 Executando com Docker Compose

```bash
# reconstruir imagem caso altere dependências
cd tubovision-capilar-system

docker compose build backend-middleware

docker compose up -d backend-middleware

docker logs -f capilar-backend-middleware
```

> Consulte os logs caso o container saia inesperadamente.

> **Importante:** o container não terá acesso a portas seriais do host por padrão. para usar a integração com pedaleira/balança via COM, você precisa executar o serviço diretamente no host ou montar o dispositivo (ex.: `--device=/dev/ttyUSB0` no Linux) ao criar o container. A pasta de evidências e o DB funcionam normalmente dentro do Compose, mas a comunicação serial costuma falhar em ambientes conteinerizados.

---

## ⚙️ Variáveis de ambiente importantes

- `SQLITE_DB_PATH` – caminho do arquivo SQLite (valor padrão definido em `docker-compose.yml`).
- `PYTHONUNBUFFERED=1` – útil para ver logs em tempo real no Docker.
- `EVIDENCE_BASE_PATH` – caminho base para pastas `ok`/`ng` de evidências. Se definido, o serviço usa esse diretório em vez dos caminhos padrão (`./evidencias` ou `/app/evidencias`).

**Serial/autoconnect**
- `SERIAL_PORT` – porta a ser aberta automaticamente no startup (ex: `COM3` ou `/dev/ttyUSB0`).
- `SERIAL_BAUDRATE` – baudrate padrão (padrão `115200`).
- `SERIAL_AUTOCONNECT` – se `true`, tenta conectar à porta especificada durante o boot e inicia o watcher serial.

As demais opções estão descritas em `config.py` e podem ser sobrescritas por um arquivo `.env`.

---

## 📡 Endpoints & WebSocket

### WebSocket (push)
**URL:** `ws://<host>:8001/ws/capilar-results`

Eventos emitidos:

| Evento                 | Significado                                   | Payload exemplo                                             |
|-----------------------|-----------------------------------------------|-------------------------------------------------------------|
| `flow_timer:start`    | Timer de vazão iniciado                       | *nenhum*                                                    |
| `flow_timer:stop`     | Timer parado; fluxômetro retornou valor        | `{result_id, elapsed_seconds, status, valor}`               |
| `pedal:start`         | Pedaleira enviada (manual / serial)           | `{equipamento, source, ...}`                                |
| `evidence_folders:update` | Pasta de evidências foi atualizada       | `{ok_count, ng_count}`                                      |


### API REST principais

#### Resultados capilar
- `GET /api/capilar-results` – lista todos
- `GET /api/capilar-results/{id}` – detalhes
- `POST /api/capilar-results` – cria novo e inicia timer
- `GET /api/capilar-results/evidence-summary` – resumo das pastas de evidências (mesmo que o watcher embarcado também envie atualizações por WebSocket)

#### Teste de vazão (simulação)
- `GET /api/capilar-results/vazao` – gera resultado OK/NG. Se um timer estiver ativo, ele é parado e o evento `flow_timer:stop` é emitido.

#### Serial / pedaleira
- `GET  /api/serial/ports` – lista portas disponíveis.
- `POST /api/serial/connect` – conectar porta (body `{port, baudrate}`).
- `POST /api/serial/disconnect` – desconectar.
- `GET  /api/serial/status` – estado atual da conexão.
- `GET  /api/serial/read?timeout=1.0` – lê uma linha (interpreta `START` e resultados de vazão).
- `POST /api/serial/receive` – envia texto arbitrário para ser processado como se viesse da serial (útil para testes ou dispositivos HTTP).
- `POST /api/serial/serial/send` – envia comando para a serial.
- `POST /api/serial/pedal/start` – registro manual de acionamento da pedaleira.

> Consulte a documentação Swagger para detalhes de schema.


### Endpoints auxiliares
- `GET /health` – cheque de saúde simples (`{"status":"ok"}`).
- `GET /ws-info` – confirma que o servidor está rodando e informa o caminho do WebSocket.
- `GET /` – rota raiz com mensagem de teste.
- `GET /evidencias/{path}` – serve arquivos de evidência para debugging (mesmo conteúdo montado em `/evidencias` como StaticFiles).

> As rotas auxiliares não precisam ser usadas em produção, mas ajudam no desenvolvimento e na depuração.

---

## 📝 Exemplos úteis

**Criar resultado capilar**
```json
POST /api/capilar-results
{
  "item_id": "ABC123",
  "timestamp_fim": "2026-02-19T12:34:56Z",
  "turno": "turno_1",
  "resultado": "APROVADO"
}
```

**Payload de `flow_timer:stop` recebido no frontend**
```json
{
  "type": "flow_timer:stop",
  "result_id": 123,
  "elapsed_seconds": 4.2,
  "status": "OK",
  "valor": 11234
}
```

**Simular pedal via HTTP**
```bash
curl -X POST http://localhost:8001/api/serial/pedal/start \
  -H "Content-Type: application/json" \
  -d '{"equipamento":"01","source":"manual","force_start":false}'
```

**Mensagens reconhecidas pela rota `/api/serial/read`**
- `START` → inicia pedal
- `APROVADO 11234` / `ok,11234` / `NG:10001` / `REPROVADO` → resultado de vazão; timer é parado e evento WS é emitido.

---

## 🔧 Testes & ferramentas úteis

- **Serial (debug):**
  - Windows: `com0com` ou `python -m serial.tools.miniterm COM3 115200`
  - Linux/macOS: `socat -d -d pty,raw,echo=0 pty,raw,echo=0`
- **Health:** `curl http://localhost:8001/health`
- **WebSocket:** `wscat`, devtools do navegador, etc.

---

## 👀 Observabilidade & comportamento

- Logs configurados em `logging.basicConfig(level=logging.INFO)` mostram conexões e eventos.
- `SerialDAO` utiliza `RLock` para proteger leituras/escritas concorrentes.
- Persistência via SQLite, caminho configurado por `SQLITE_DB_PATH`.

---

## ⚠️ Problemas comuns / troubleshooting

- `ImportError: cannot import name 'serial'` → instale `pyserial` e reconstrua a imagem (`pip install -r requirements.txt`).
- Container `capilar-backend-middleware` fecha ao iniciar → verifique `docker logs`; reconstruir imagem após correção de código.
- WebSocket não conecta → confirme URL correta e servidor ativo.

---

## 🤝 Desenvolvimento / contribuições

A base está organizada em:
```
backend-middleware/
├── main.py
├── config.py
├── requirements.txt
├── controllers/
├── services/
├── dao/
├── models/
└── schemas/
```

