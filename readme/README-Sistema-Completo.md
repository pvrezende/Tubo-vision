# 🔧 **TuboVision - Guia de Inicialização e Configuração**

## 📋 **Inicialização do Sistema**

### 1️⃣ **Iniciar Serviços Containerizados**
```bash
# Abrir Docker Desktop primeiro
# Depois executar no diretório raiz:
docker-compose up -d

# Verificar se os containers estão rodando:
docker ps
```

**Serviços que sobem automaticamente via Docker:**
- ✅ **API Principal** (porta 8000) - Banco de dados e endpoints principais
# - ❌ Frontend antigo (porta 5173) - DESATIVADO
- ✅ **Dashboard Principal** (porta 8082) - Interface de monitoramento em tempo real  
- ✅ **Dashboard Simples** (porta 8082) - Relatórios e KPIs
- ✅ **MySQL** (porta 3307) - Banco de dados principal

### 2️⃣ **Iniciar Backend-Middleware (Manual)**
```powershell
# O backend-middleware NÃO é containerizado e deve ser iniciado manualmente:

# 1. Navegar para o diretório do middleware
cd backend-middleware

# 2. Ativar ambiente virtual Python
.\venv\Scripts\Activate.ps1

# 3. Iniciar o servidor
uvicorn main:app --reload --port 8001
```

**⚠️ IMPORTANTE:** O backend-middleware deve estar rodando na **porta 8001** para:
- Receber dados das câmeras via WebSocket 
- Processar comunicação serial (equipamento de vazão)
- Coordenar a lógica FIFO entre visão computacional e teste de vazão

---

## 🎥 **Configuração de Novas Câmeras**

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
- ✅ **instance_id único** para cada câmera
- ✅ **Dados separados** por instância no banco
- ✅ **WebSocket independente** por câmera  
- ✅ **Evidências organizadas** por instance_id

#### 3. **Monitoramento Multi-Instância:**
```bash
# Verificar instâncias ativas:
GET http://localhost:8000/api/instances

# Filtrar dados por instância específica:
GET http://localhost:8000/api/inspections?instance_id=LINHA_A
GET http://localhost:8000/api/frontend/summary?date=2026-03-04&turno=1&instance_id=LINHA_A
```

---

## 🌐 **Rotas e Endpoints da API**

### **📊 Frontend Principal** - Monitoramento Operacional
```bash
# Métricas separadas (visão + vazão)
GET /api/frontend/summary?date=YYYY-MM-DD&turno=1&instance_id=CAMERA_01

# Status da fila FIFO (itens aguardando teste de vazão) 
GET /api/frontend/queue-status?instance_id=CAMERA_01

# Lista de instâncias ativas
GET /api/instances
```

**Resposta do Frontend Summary:**
```json
{
  "visao_computacional": {
    "aprovado": 45, "reprovado": 5, "eficiencia": 90.0
  },
  "teste_vazao": {
    "aprovado": 40, "reprovado": 3, "pendente": 7, "eficiencia": 93.02
  },
  "resultado_final": {
    "aprovado": 38, "eficiencia_global": 76.0  # Só produtos completos
  }
}
```

### **📈 Dashboard Simples** - KPIs Finais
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

### **🔗 Serial/Middleware** - Comunicação com Equipamentos
```bash
# Simular comando da pedaleira
POST /api/serial/receive
{
  "line": "start", 
  "source": "pedaleira"
}

# Simular resultado do equipamento
POST /api/serial/receive  
{
  "line": "APROVADO 150",
  "source": "equipamento_vazao"
}

# Status da conexão serial
GET /api/serial/status
```

---

## ⚙️ **Lógica FIFO de Dupla Aprovação**

### **🔄 Fluxo de Dados:**
```
1. 📸 Câmera captura imagem → Inspeção visual (AI)
   ↓ 
2. 💾 Resultado salvo: resultado="APROVADO"/"REPROVADO", flow_result=NULL
   ↓
3. 📋 Item entra na FILA FIFO (aguardando teste de vazão)
   ↓
4. 🚀 Comando "start" via serial → dispara teste de vazão 
   ↓
5. 📊 Resultado "APROVADO"/"REPROVADO" via serial → vincula ao item mais antigo (FIFO)
   ↓ 
6. ✅ Campo flow_result preenchido → item sai da fila
```

### **📍 Pontos de Integração:**
- **Frontend Principal:** Mostra visão + vazão separadamente
- **Dashboard Simples:** Mostra apenas dupla aprovação  
- **Serial Controller:** Gerencia fila FIFO automática
- **WebSocket:** Push de atualizações em tempo real

---

## 🔧 **Configurações por Ambiente**

### **Desenvolvimento Local:**
```bash
API_BASE="http://localhost:8000" 
MIDDLEWARE_BASE="http://localhost:8001"
MYSQL_HOST="localhost:3307"
```

### **Produção (Docker):**
```bash
API_BASE="http://capilar-api:8000"
MIDDLEWARE_BASE="http://host.docker.internal:8001"  # middleware não containerizado
MYSQL_HOST="capilar-mysql:3306"
```

---

## 🚨 **Troubleshooting**

### **Problema:** API não responde aos novos endpoints
```bash
# Solução: Rebuild do container da API
docker-compose down api
docker-compose up -d --build api
```

### **Problema:** Middleware não conecta com serial
```bash
# Verificar porta COM disponível
GET http://localhost:8001/api/serial/ports

# Conectar manualmente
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

---

## 📚 **Arquivos de Referência**

- **📄 FIFO_LOGIC_GUIDE.md** - Documentação detalhada da lógica
- **🧪 test_fifo_logic.py** - Script de teste da lógica FIFO
- **📡 test_serial_simulation.py** - Simulação da comunicação serial
- **🐳 docker-compose.yml** - Configuração dos containers
- **⚙️ api/app/routes.py** - Implementação dos endpoints

---

## 🎯 **Resumo dos Acessos**

| Serviço | URL | Função |
|---------|-----|---------|
| **Dashboard Principal** | http://localhost:8082 | Monitoramento em tempo real + KPIs |
| ❌ **Frontend antigo** | ~~http://localhost:5173~~ | DESATIVADO |
| **API Principal** | http://localhost:8000/docs | Swagger da API |
| **Backend-Middleware** | http://localhost:8001 | Serial + WebSocket |
| **MySQL** | localhost:3307 | Banco de dados |

**🚀 Sistema pronto para produção com lógica FIFO e dupla aprovação!**

