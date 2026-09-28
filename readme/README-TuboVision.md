> ⚠️ O frontend antigo (porta 5173) foi descontinuado.
> O sistema agora utiliza o dashboard na porta 8082.

# **TuboVision - Guia de Inicialização e Configuração**

## **Inicialização do Sistema**

### 1. **Iniciar Serviços Containerizados**
```bash
# Abrir Docker Desktop primeiro
# Depois executar no diretório raiz:
docker-compose up -d

# Verificar se os containers estão rodando:
docker ps
```

**Serviços que sobem automaticamente via Docker:**
- **API Principal** (porta 8000) - Banco de dados e endpoints principais
# ❌ Frontend antigo (porta 5173) - DESATIVADO
- **Dashboard Principal** (porta 8082) - Monitoramento em tempo real + KPIs
- **MySQL** (porta 3307) - Banco de dados principal

### 2. **Iniciar Backend-Middleware (Manual)**
```powershell
# O backend-middleware NÃO é containerizado/nem deve ser! deve ser iniciado manualmente:

# 1. Navegar para o diretório do middleware
cd backend-middleware

# 2. Ativar ambiente virtual Python
.\venv\Scripts\Activate.ps1

# 3. Iniciar o servidor
uvicorn main:app --reload --port 8001
```

---

## **Configuração de Novas Câmeras**

### **Adicionar Nova Instância de Câmera**

Cada câmera opera como uma **instância independente** com seu próprio `instance_id`:

#### 1. **Execução da Câmera:**
```bash
# Para cada nova câmera, execute:
python run_tk_*.py --instance-id CAMERA_01

# Exemplo para múltiplas câmeras:
python run_tk.py --instance-id LINHA_A    # Câmera da Linha A  
python run_tk_teste.py --instance-id LINHA_B    # Câmera da Linha B
python run_tk_dash.py --instance-id QC_MANUAL   # Controle manual
```

#### 2. **Configuração Automática:**
- **instance_id único** para cada câmera
- **Dados separados** por instância no banco
- **WebSocket independente** por câmera  
- **Evidências organizadas** por instance_id

#### 3. **Monitoramento Multi-Instância:**
```bash
# Verificar instâncias ativas:
GET http://localhost:8000/api/instances

# Filtrar dados por instância específica:
GET http://localhost:8000/api/inspections?instance_id=LINHA_A
GET http://localhost:8000/api/frontend/summary?date=2026-03-04&turno=1&instance_id=LINHA_A
```

---

## **Rotas e Endpoints da API**

### **API Operacional (/api/frontend)** - Monitoramento Operacional
```bash
# Métricas separadas (visão + vazão)
GET /api/frontend/summary?date=YYYY-MM-DD&turno=1&instance_id=CAMERA_01

# Status da fila FIFO (itens aguardando teste de vazão) 
GET /api/frontend/queue-status?instance_id=CAMERA_01

# Lista de instâncias ativas
GET /api/instances
```

### **Dashboard Simples** - KPIs Finais
```bash
# Apenas produtos APROVADOS EM AMBOS os testes (dupla aprovação)
GET /api/dashboard/summary?date=YYYY-MM-DD&turno=1&instance_id=CAMERA_01
GET /api/dashboard/hourly?date=YYYY-MM-DD&turno=1&instance_id=CAMERA_01
```

**Critério do Dashboard:** 
```sql
APROVADO = (resultado='APROVADO' AND flow_result='APROVADO')
REPROVADO = qualquer outra situação (falha visão/vazão/pendente)
```

---

## **Lógica FIFO de Dupla Aprovação**

### **Fluxo de Dados:**
```
1. Câmera captura imagem → Inspeção visual (AI)
   ↓ 
2. Resultado salvo: resultado="APROVADO"/"REPROVADO", flow_result=NULL
   ↓
3. Item entra na FILA FIFO (aguardando teste de vazão)
   ↓
4. Comando "start" via serial (operador/sistema) → dispara teste de vazão 
   ↓
5. Resultado "APROVADO"/"REPROVADO" via serial → vincula ao item mais antigo (FIFO)
   ↓ 
6. Campo flow_result preenchido → item sai da fila
```

### **Pontos de Integração:**
- **API Operacional (/api/frontend):** Visão + vazão separadamente
- **Dashboard Simples:** Mostra apenas dupla aprovação  
- **Serial Controller:** Gerencia fila FIFO automática
- **WebSocket:** Push de atualizações em tempo real

---

## **Configurações por Ambiente**

### **Desenvolvimento Local:**
```bash
API_BASE="http://localhost:8000" 
MIDDLEWARE_BASE="http://localhost:8001"
MYSQL_HOST="localhost:3307"
```

# Conectar manualmente
```bash
POST http://localhost:8001/api/serial/connect
{
  "port": "COM3",
  "baudrate": 9600
}
```

### **Problema:** Fila FIFO não associa corretamente
```bash
# Debug: verificar itens pendentes na fila
GET http://localhost:8000/api/frontend/queue-status

# Debug: logs do middleware  
docker logs -f backend-middleware  # se fosse containerizado
# OU verificar logs no terminal do uvicorn
```

## **Resumo dos Acessos**

| Serviço | URL | Função |
|---------|-----|---------|
| ❌ **Frontend antigo** | ~~http://localhost:5173~~ | DESATIVADO |
| **Dashboard Simples** | http://localhost:8082 | KPIs e relatórios |
| **API Principal** | http://localhost:8000/docs | Swagger da API |
| **Backend-Middleware** | http://localhost:8001 | Serial + WebSocket |
| **MySQL** | localhost:3307 | Banco de dados |

**Sistema pronto para produção com lógica FIFO e dupla aprovação!**

