# API Service

Este componente FastAPI é responsável por persistir inspeções capilares em um banco de dados MySQL e encaminhar os dados para o *backend-middleware*, que por sua vez é consumido pelo frontend.

O serviço também oferece alguns endpoints auxiliares usados pela interface web (dashboard) e por ferramentas de diagnóstico.

---

## 🚀 Visão geral

- **Framework:** FastAPI + Uvicorn
- **Banco de dados:** MySQL (configurado via variáveis de ambiente)
- **Porta padrão:** `8000` (ou conforme `--port` do uvicorn)
- **Forward:** POSTs para o middleware em `BACKEND_MIDDLEWARE_URL`
- **Dashboard estático:** serve arquivos em `/dashboard` caso `STATIC_DASHBOARD_PATH` esteja preenchido

### Principais responsabilidades

1. Armazenar inspeções no MySQL (`inspections` table).
2. Encaminhar cada inspeção recebida ao backend-middleware.
3. Oferecer endpoints REST para listar/criar inspeções e gerar estatísticas para o dashboard.
4. Servir dashboard estático (frontend React/Vite) se disponível.

---

## 🛠️ Começando (desenvolvimento)

```bash
cd tubovision-capilar-system/api
```

1. (opcional) crie/ative um virtualenv.
2. `pip install -r requirements.txt`
3. Ajuste variáveis de ambiente (veja abaixo) ou copie `.env.example` para `.env`.
4. Rode o servidor de desenvolvimento:

```bash
uvicorn app.main:app --reload --port 8000
```

A documentação interativa fica disponível em `http://localhost:8000/docs` (Swagger) e `http://localhost:8000/redoc`.

---

## 📦 Executando com Docker

O serviço pode ser empacotado com o `Dockerfile` da pasta `api` e executado isoladamente ou via `docker compose` (a raiz do projeto já define o serviço `api`).

Exemplo simples:

```bash
cd tubovision-capilar-system/api
# constrói imagem
docker build -t capilar-api .
# atua com variáveis de ambiente
docker run -e DB_HOST=... -e DB_USER=... -e DB_PASSWORD=... -e BACKEND_MIDDLEWARE_URL=http://localhost:8001 capilar-api
```

> No compose principal (`docker-compose.yml` do workspace) o serviço `api` já está configurado com ligação ao MySQL.

---

## ⚙️ Variáveis de ambiente

| Nome | Descrição | Padrão |
|------|-----------|--------|
| `DB_HOST` | Host MySQL | `localhost` |
| `DB_PORT` | Porta MySQL | `3306` |
| `DB_USER` | Usuário do banco | `capilar` |
| `DB_PASSWORD` | Senha do banco | `capilar123` |
| `DB_NAME` | Nome da base | `capilar_inspecao` |
| `DB_ECHO` | Logar SQL | `false` |
| `TIMEZONE` | Timezone usada nas queries | `America/Manaus` |
| `STATIC_DASHBOARD_PATH` | caminho para arquivos estáticos do dashboard | `../dashboard` |
| `EVIDENCE_BASE_PATH` | pasta de evidências (não usada internamente, mas pode ser lida pelo dashboard) | `./evidencias` |
| `BACKEND_MIDDLEWARE_URL` | URL base do serviço backend-middleware (ex: `http://localhost:8001`) | _sem valor_ |

---

## 📡 Endpoints

### Inspeções
- `GET /api/inspections` – lista as 500 inspeções mais recentes do MySQL.
- `POST /api/inspections` – cria uma nova inspeção (payload JSON conforme `InspectionIn`).

### Dashboard
- `GET /api/dashboard/summary?date=YYYY-MM-DD&turno=X` – resumo aprovado/reprovado para a data/turno.
- `GET /api/dashboard/hourly?date=YYYY-MM-DD&turno=X` – estatísticas por hora para gráficos.

### Utilitários
- `GET /api/health` – cheque de saúde simples.

### Arquivos estáticos
- `/dashboard` – servido automaticamente se `STATIC_DASHBOARD_PATH` apontar para um diretório válido.

---

## 📚 Estrutura do projeto

```
api/
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── db.py
│   ├── forward_to_backend_middleware.py
│   ├── init_db.py
│   ├── main.py
│   ├── models.py
│   ├── routes.py
│   └── schemas.py
├── Dockerfile
├── requirements.txt
└── .env.example
```

---

## 👀 Observações

- O serviço não depende diretamente da pasta de evidências; ela é usada apenas pelo dashboard cliente.
- Se `BACKEND_MIDDLEWARE_URL` não estiver configurado, as inspeções ainda serão salvas no MySQL, mas o frontend não verá os dados (o middleware é que distribui os resultados aos clientes).
- A tabela de inspeções é criada automaticamente no *startup*.

---

**Contribuições são bem‑vindas!** Mantenha o README atualizado ao adicionar novas rotas ou variáveis.
