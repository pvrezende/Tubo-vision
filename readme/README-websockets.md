# Sistema WebSocket - TuboVision Capilar

## 📡 Visão Geral

O sistema **TuboVision Capilar** implementa comunicação **bidirecional em tempo real** através de WebSockets para garantir que o **dashboard único consolidado** receba atualizações instantâneas de todas as linhas de produção sem necessidade de polling ou refresh manual.

## 🎯 Por que WebSocket é Necessário?

### **Problema Resolvido:**
- **Latência Zero**: Inspeções aparecem instantaneamente no dashboard consolidado
- **Consolidação Multi-Linha**: Todas as linhas de produção alimentam UM ÚNICO dashboard
- **Eficiência de Rede**: Elimina polling HTTP desnecessário (requisições a cada X segundos)
- **UX Responsiva**: Interface reativa que atualiza automaticamente quando nova inspeção é processada
- **Lógica Unificada**: Aprovação baseada em **vazão E capilar** simultaneamente

### **Cenários de Uso:**
1. **Dashboard Único**: Todas as linhas (A, B, C-noite, D-dev) alimentam um dashboard consolidado
2. **Aprovação Combinada**: Item só é APROVADO se passou em vazão E capilar, senão REPROVADO
3. **Timer de Fluxo**: Cronômetro de produção global em tempo real
4. **Evidências Consolidadas**: Contadores agregados de todas as linhas
5. **Status Serial**: Comunicação PLC de todas as linhas reflete no dashboard único

---

## 🏗️ Arquitetura do Sistema

```mermaid
graph TB
    A[Linha A - Vazão/Capilar] --> B[API FastAPI :8000]
    C[Linha B - Vazão/Capilar] --> B
    D[Linha C-Noite - Vazão/Capilar] --> B
    E[Linha D-Dev - Vazão/Capilar] --> B
    
    B --> F[MySQL Database]
    B --> G[Backend-Middleware :8001]
    G --> H[Dashboard Único :8082]
    <!-- H --> I[Frontend React :5173] -->
    
    B --> J[WebSocket Global API]
    G --> K[WebSocket Global Backend]
    
    J --> H
    K --> H
    
    subgraph "Lógica de Aprovação"
        L[Teste Vazão: OK] --> M{Vazão E Capilar?}
        N[Teste Capilar: OK] --> M
        M -->|SIM| O[APROVADO]
        M -->|NÃO| P[REPROVADO]
    end
```

### **Sistema WebSocket Consolidado:**

1. **WebSocket Global API**:
   - **URL**: `ws://localhost:8000/ws/global`
   - **Escopo**: Agregação de todas as linhas de produção
   - **Uso**: Notificações consolidadas para dashboard único

2. **WebSocket Global Backend**:
   - **URL**: `ws://localhost:8001/ws/capilar-results`
   - **Escopo**: Sistema completo (timers, contadores, status)
   - **Uso**: Dados agregados de todas as linhas para dashboard único

### **Lógica de Aprovação Consolidada:**
- **APROVADO**: Item passou em **vazão E capilar** ✅
- **REPROVADO**: Item falhou em **vazão OU capilar** ❌

---

## ⚙️ Implementação Técnica

### **1. WebSocket Global Manager (`api/app/ws_manager.py`)**

```python
class ConnectionManager:
    def __init__(self):
        # Conexões globais para dashboard consolidado
        self.global_connections: List[WebSocket] = []
```

**Funcionalidades:**
- **Dashboard Consolidado**: Todas as conexões recebem dados de todas as linhas
- **Broadcast Global**: Mensagens vão para todos os clientes conectados
- **Agregação Automática**: Combina resultados de vazão + capilar

### **2. WebSocket Global Route (`api/app/ws_routes.py`)**

```python
@ws_router.websocket("/ws/global")
async def websocket_global(websocket: WebSocket):
    await manager.connect_global(websocket)
    # Confirmação de conexão
    await websocket.send_text(json.dumps({
        "type": "connected", 
        "scope": "global_dashboard"
    }))
```

**Características:**
- **URL Única**: `/ws/global` para dashboard consolidado
- **Dados Agregados**: Recebe de todas as linhas (A, B, C-noite, D-dev)
- **Lógica Unificada**: Processa aprovação baseada em vazão E capilar

### **3. Backend WebSocket (`backend-middleware/main.py`)**

```python
@app.websocket("/ws/capilar-results")
async def ws_capilar_results(websocket: WebSocket):
    await websocket.accept()
    register(websocket)
    await websocket.send_json({"type": "connected", "scope": "global"})
    # Dashboard único recebe dados consolidados
```

**Responsabilidades:**
- **Consolidação Global**: Processa dados de todas as linhas
- **Timer de Fluxo global**: Cronômetro de produção consolidado
- **Aprovação Combinada**: Lógica vazão E capilar

---

## 📊 Fluxo de Dados Consolidado

### **1. Lógica de Aprovação Consolidada**

```
[Linha A/B/C/D] → [Teste Vazão] → [Teste Capilar] → [Lógica Aprovação] → [Dashboard Único]
                         ↓              ↓                     ↓
                    [Resultado:]   [Resultado:]         [Se Vazão=OK E Capilar=OK]
                    OK ou NG       OK ou NG             → APROVADO, senão REPROVADO
```

**Código de Consolidação:**
```python
# Lógica de aprovação consolidada
def processar_resultado_final(vazao_resultado, capilar_resultado):
    if vazao_resultado == "APROVADO" and capilar_resultado == "APROVADO":
        return "APROVADO"
    else:
        return "REPROVADO"  # Falhou em qualquer teste

# Broadcast para dashboard único
ws_manager.broadcast_global({
    "type": "inspection_consolidated",
    "item_id": item_id,
    "vazao_resultado": vazao_resultado,
    "capilar_resultado": capilar_resultado, 
    "resultado_final": resultado_final,
    "linha_origem": instance_id,
    "timestamp": datetime.now().isoformat()
})
```

### **2. Dashboard Único - Agregação de Todas as Linhas**

**Código no `api/app/routes.py`:**
```python
# Envia para dashboard consolidado (não por instância)
from .ws_manager import manager as ws_manager
ws_manager.broadcast_global({
    "type": "new_inspection_consolidated",
    "item_id": row.item_id,
    "linha_origem": final_instance_id,  # linha-a, linha-b, etc.
    "teste_vazao": row.vazao_resultado,
    "teste_capilar": row.capilar_resultado,
    "resultado_final": row.resultado_final,  # APROVADO se ambos OK
    "timestamp_fim": row.timestamp_fim.isoformat()
})
```

### **3. Timer de Fluxo Consolidado**

**Start Timer Global:**
```python
# backend-middleware/controllers/capilar_result_controller.py
broadcast_new_result({
    "type": "flow_timer:start_global",
    "item_id": item_id,
    "linha_origem": instance_id,
    "timestamp_start": ts.isoformat(),
    "testes_pendentes": ["vazao", "capilar"]
})
```

**Stop Timer com Resultado Final:**
```python
broadcast_new_result({
    "type": "flow_timer:stop_global", 
    "item_id": item_id,
    "linha_origem": instance_id,
    "elapsed_seconds": elapsed_seconds,
    "teste_vazao": "APROVADO/REPROVADO",
    "teste_capilar": "APROVADO/REPROVADO", 
    "resultado_final": "APROVADO/REPROVADO"  # Lógica combinada
})
```

### **3. Monitoramento de Evidências**

```python
# Watcher automático de pastas evidencias/ok e evidencias/ng
broadcast_new_result({
    "type": "evidence_folders:update",
    "ok": n_ok,
    "ng": n_ng,
    "ok_files": sorted(ok_files)[:20]
})
```

---

## 🔌 Como Conectar ao WebSocket

### **Cliente JavaScript do Dashboard**

```javascript
// Conexão única para dashboard consolidado
const ws_global = new WebSocket('ws://localhost:8000/ws/global');

ws_global.onopen = () => {
    console.log('Conectado ao WebSocket Global - Dashboard Consolidado');
};

ws_global.onmessage = (event) => {
    const data = JSON.parse(event.data);
    
    switch(data.type) {
        case 'connected':
            console.log(`Conectado ao dashboard: ${data.scope}`);
            break;
        case 'inspection_consolidated': 
            // Nova inspeção consolidada (todas as linhas)
            updateConsolidatedTable(data);
            break;
        case 'flow_timer:start_global':
            // Timer iniciado em qualquer linha
            startGlobalTimer(data.item_id, data.linha_origem);
            break;
        case 'flow_timer:stop_global':
            // Timer parado com resultado final
            stopGlobalTimer(data.item_id, {
                vazao: data.teste_vazao,
                capilar: data.teste_capilar,
                final: data.resultado_final
            });
            break;
    }
};

// Conexão backend para dados agregados
const ws_backend = new WebSocket('ws://localhost:8001/ws/capilar-results');

ws_backend.onmessage = (event) => {
    const data = JSON.parse(event.data);
    
    switch(data.type) {
        case 'evidence_folders:update':
            // Atualiza contadores consolidados de todas as linhas
            updateConsolidatedCounters(data.ok, data.ng);
            break;
    }
};
```

### **Exemplo de Dashboard Consolidado**

```javascript
// Estrutura da tabela consolidada
function updateConsolidatedTable(data) {
    const tableRow = `
        <tr class="${data.resultado_final === 'APROVADO' ? 'success' : 'danger'}">
            <td>${data.item_id}</td>
            <td>${data.linha_origem}</td>
            <td class="${data.teste_vazao === 'APROVADO' ? 'text-success' : 'text-danger'}">
                ${data.teste_vazao}
            </td>
            <td class="${data.teste_capilar === 'APROVADO' ? 'text-success' : 'text-danger'}">
                ${data.teste_capilar}
            </td>
            <td class="${data.resultado_final === 'APROVADO' ? 'text-success' : 'text-danger'}">
                <strong>${data.resultado_final}</strong>
            </td>
            <td>${new Date(data.timestamp).toLocaleTimeString()}</td>
        </tr>
    `;
    document.getElementById('consolidated-table').innerHTML = tableRow + 
        document.getElementById('consolidated-table').innerHTML;
}
```

### **Teste Manual via Browser DevTools**

```javascript
// Console do navegador - Dashboard Consolidado
const ws = new WebSocket('ws://localhost:8000/ws/global');
ws.onmessage = (e) => {
    const data = JSON.parse(e.data);
    console.log('Dashboard Global:', data);
    
    if (data.type === 'inspection_consolidated') {
        console.log(`Item: ${data.item_id}, Linha: ${data.linha_origem}`);
        console.log(`Vazão: ${data.teste_vazao}, Capilar: ${data.teste_capilar}`);
        console.log(`RESULTADO FINAL: ${data.resultado_final}`);
    }
};

// Teste backend agregado
const ws2 = new WebSocket('ws://localhost:8001/ws/capilar-results'); 
ws2.onmessage = (e) => console.log('Backend Global:', JSON.parse(e.data));
```

---

## 🛡️ Gerenciamento de Conexões

### **Reconexão Automática**

```javascript
class WebSocketManager {
    constructor(url) {
        this.url = url;
        this.reconnectDelay = 1000;
        this.maxReconnectDelay = 30000;
        this.connect();
    }
    
    connect() {
        this.ws = new WebSocket(this.url);
        
        this.ws.onclose = () => {
            console.log('WebSocket desconectado, tentando reconectar...');
            setTimeout(() => {
                this.reconnectDelay = Math.min(
                    this.reconnectDelay * 2, 
                    this.maxReconnectDelay
                );
                this.connect();
            }, this.reconnectDelay);
        };
        
        this.ws.onopen = () => {
            this.reconnectDelay = 1000; // Reset delay
            console.log('WebSocket reconectado');
        };
    }
}

// Uso:
// const wsManager = new WebSocketManager('ws://localhost:8000/ws/linha-a');
```

### **Limpeza de Conexões Mortas**

O sistema automaticamente remove conexões inativas:

```python
# api/app/ws_manager.py
dead: List[WebSocket] = []
for ws in list(connections):
    try:
        await ws.send_text(text)
    except Exception:
        dead.append(ws)  # Marca para remoção

for ws in dead:
    self.disconnect(ws, room)  # Remove conexões mortas
```

---

## 📋 Endpoints Consolidados

| **Serviço** | **URL** | **Descrição** |
|-------------|---------|---------------|
| **Dashboard Global** | `http://localhost:8082` | Dashboard único consolidado |
<!-- | **Frontend Global** | `http://localhost:5173` | Interface única para todas as linhas | -->
| **API WebSocket** | `ws://localhost:8000/ws/global` | WebSocket consolidado para dashboard |
| **Backend WebSocket** | `ws://localhost:8001/ws/capilar-results` | WebSocket global do sistema |
| **API Inspeções** | `GET http://localhost:8000/api/inspections` | Todas as inspeções consolidadas |
| **Info API** | `GET http://localhost:8000/ws-info` | Status WebSocket API |
| **Info Backend** | `GET http://localhost:8001/ws-info` | Status WebSocket Backend |

### **Tipos de Mensagens WebSocket Consolidadas**

| **Tipo** | **Origem** | **Payload** | **Descrição** |
|----------|------------|-------------|---------------|
| `connected` | API/Backend | `{type, scope: "global"}` | Confirmação conexão dashboard |
| `inspection_consolidated` | API | `{tipo, item_id, linha_origem, teste_vazao, teste_capilar, resultado_final}` | Nova inspeção processada |
| `flow_timer:start_global` | Backend | `{type, item_id, linha_origem, timestamp_start}` | Timer produção iniciado |
| `flow_timer:stop_global` | Backend | `{type, item_id, elapsed_seconds, teste_vazao, teste_capilar, resultado_final}` | Timer parado com resultado |
| `evidence_folders:update` | Backend | `{type, ok, ng, ok_files, ng_files}` | Contadores consolidados |

### **Exemplo de Payload Consolidado**

```json
{
  "type": "inspection_consolidated",
  "item_id": "TUBO-001",
  "linha_origem": "linha-a",
  "teste_vazao": "APROVADO",
  "teste_capilar": "REPROVADO", 
  "resultado_final": "REPROVADO",
  "timestamp_fim": "2026-03-06T14:30:15.123Z",
  "evidence_vazao_path": "evidencias/vazao/TUBO-001.jpg",
  "evidence_capilar_path": "evidencias/capilar/TUBO-001.jpg"
}
```

---

## 🔧 Configuração e Deploy

### **Variáveis de Ambiente**

```bash
# API WebSocket
API_HOST=localhost
API_PORT=8000
WS_API_PATH=/ws/{instance_id}

# Backend WebSocket  
BACKEND_HOST=localhost
BACKEND_PORT=8001
WS_BACKEND_PATH=/ws/capilar-results
```

### **Docker Configuration**

```yaml
# docker-compose.yml
services:
  api:
    ports:
      - "8000:8000"
    # WebSocket disponível externamente
    
  backend-middleware:
    ports: 
      - "8001:8001"
    # WebSocket disponível externamente
```

### **Proxy/Load Balancer (Nginx)**

```nginx
# Para produção com Nginx
location /ws/ {
    proxy_pass http://api:8000;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
}

location /backend-ws/ {
    proxy_pass http://backend:8001/ws/;
    proxy_http_version 1.1; 
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

---

## 🧪 Testes e Validação

### **Scripts de Teste Disponíveis**

```bash
# Teste integração WebSocket
python tests/run_integration_tests.py

# Teste multi-instance WebSocket
python simulate_multi_instance.py

# Relatório detalhado (inclui WebSocket)
python tests/generate_friendly_report.py
```

### **Teste Manual Via CLI**

```bash
# Instalar ferramenta wscat
npm install -g wscat

# Teste API WebSocket
WS_API_PATH=/ws/global

# Teste Backend WebSocket  
wscat -c ws://localhost:8001/ws/capilar-results
```

### **Validação de Conectividade**

```bash
# Verifica se WebSocket está ativo
curl http://localhost:8000/ws-info
curl http://localhost:8001/ws-info

# Resposta esperada:
{"websocket_path": "/ws/capilar-results", "status": "ok"}
```

---

## 🐛 Troubleshooting

### **Problemas Comuns**

| **Problema** | **Causa** | **Solução** |
|-------------|-----------|-------------|
| Conexão recusada | Serviço não iniciado | `uvicorn api.app.main:app --port 8000` |
| CORS error | Frontend domínio incorreto | Adicionar origem no `CORSMiddleware` |
| Reconexão infinita | URL WebSocket incorreta | Verificar `ws://` vs `wss://` |
| Mensagens duplicadas | Múltiplas conexões | Implementar singleton WebSocket |

### **Debug Logs**

```python
import logging
logging.basicConfig(level=logging.DEBUG)

# Logs WebSocket no console:
# DEBUG:api.app.ws_manager:WS conectado: room=linha-a total=1
# DEBUG:api.app.ws_routes:WebSocket desconectado: instance_id=linha-a
```

### **Monitoring WebSocket Connections**

```python
# Endpoint para debug (adicionar em desenvolvimento)
@app.get("/debug/ws-rooms")
def debug_ws_rooms():
    from .ws_manager import manager
    return {
        "rooms": {
            room: len(connections) 
            for room, connections in manager.rooms.items()
        }
    }
```

---

## 🎯 Resumo Executivo

O **sistema WebSocket** do TuboVision é **fundamental** para:

✅ **Dashboard Único**: Consolidação de todas as linhas em uma interface unificada  
✅ **Lógica Combinada**: Aprovação baseada em **vazão E capilar** simultaneamente  
✅ **Performance**: Atualizações instantâneas sem overhead de polling  
✅ **Visibilidade Total**: Monitoramento de todas as linhas em tempo real  
✅ **UX Superior**: Interface reativa que reflete o estado real da produção  

### **Arquitetura Consolidada:**
- **Uma URL WebSocket**: `ws://localhost:8000/ws/global`
- **Um Dashboard**: `http://localhost:8082` (todas as linhas)  
- **Aprovação Inteligente**: APROVADO apenas se **vazão=OK E capilar=OK**
- **Dados Agregados**: Todas as linhas (A, B, C-noite, D-dev) alimentam o dashboard único

**Resultado**: Dashboard que mostra o **estado consolidado** de toda a produção em **tempo real**, com lógica de qualidade baseada em **múltiplos testes combinados** - essencial para operações industriais críticas.

### **Fluxo Simplificado:**
```
[Linhas A/B/C/D] → [Testes Vazão+Capilar] → [Dashboard Único] → [Decisão Final]
```

---

*Documentação atualizada: Março 2026*  
*Sistema WebSocket Consolidado | TuboVision Capilar v1.0*
