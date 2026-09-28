# Guia da Lógica FIFO - Dupla Aprovação

## Arquitetura Implementada

### 1. **Frontend Principal** (frontend/)
- **Propósito**: Monitoramento em tempo real da operação
- **Dados Exibidos**: Resultados separados (visão computacional + teste vazão)  
- **Endpoints**: `/api/frontend/summary` e `/api/frontend/queue-status`

### 2. **Dashboard Simples** (dashboard/)
- **Propósito**: Relatórios estatísticos e KPIs da produção
- **Dados Exibidos**: **APENAS itens aprovados EM AMBOS os testes** 
- **Endpoints**: `/api/dashboard/summary` e `/api/dashboard/hourly`

---

## Lógica FIFO de Associação

### Fluxo de Dados

```
1. Imagem capturada → Inspeção visual (AI) 
   ↓
2. Resultado salvo: resultado="APROVADO"/"REPROVADO", flow_result=NULL
   ↓  
3. Item entra na FILA FIFO (aguardando teste vazão)
   ↓
4. Comando "start" via serial → dispara teste vazão 
   ↓
5. Resultado "APROVADO"/"REPROVADO" via serial → vincula ao item mais antigo
   ↓
6. Campo flow_result preenchido = item sai da fila
```

### Critérios de Aprovação Final

**Dashboard Simples** conta como "APROVADO" apenas quando:
```sql
resultado="APROVADO" AND flow_result="APROVADO"
```

**Qualquer outra situação é "REPROVADO":**
- `resultado="REPROVADO"` (falha na visão)
- `flow_result="REPROVADO"` (falha no teste vazão) 
- `flow_result=NULL` (ainda aguardando teste vazão)

---

## Novos Endpoints da API

### Frontend Principal

#### GET `/api/frontend/summary?date=2026-03-04&turno=1`
```json
{
  "date": "2026-03-04",
  "turno": "1", 
  "visao_computacional": {
    "aprovado": 45,
    "reprovado": 5,
    "total": 50,
    "eficiencia": 90.0
  },
  "teste_vazao": {
    "aprovado": 40,
    "reprovado": 3,
    "pendente": 7,
    "total": 43, 
    "eficiencia": 93.02
  },
  "resultado_final": {
    "aprovado": 38,
    "total_processado": 50,
    "eficiencia_global": 76.0
  }
}
```

#### GET `/api/frontend/queue-status`
```json
{
  "total_na_fila": 7,
  "fila_fifo": [
    {
      "id": 123,
      "item_id": "TUBO_20260304_001",
      "timestamp_fim": "2026-03-04T14:30:15",
      "resultado_visao": "APROVADO", 
      "aguardando_vazao_ha_segundos": 45,
      "evidence_path": "/evidencias/TUBO_20260304_001.jpg"
    }
  ]
}
```

### Dashboard Simples (Mantidos)

#### GET `/api/dashboard/summary?date=2026-03-04&turno=1` 
```json
{
  "date": "2026-03-04",
  "turno": "1",
  "aprovado": 38,     // APENAS dupla aprovação
  "reprovado": 12,    // qualquer falha ou pendência  
  "total": 50,
  "eficiencia": 76.0  // eficiência **real** de produção
}
```

---

## Implementação nos Frontends

### Frontend Principal - Modificações Necessárias

1. **Alterar API calls** em `frontend/src/api/api.ts`:
   ```typescript
   // Trocar de /dashboard/summary para /frontend/summary
   export async function getFrontendSummary() {
     return fetch('/api/frontend/summary?date=...')
   }
   ```

2. **Adicionar componente de fila FIFO**:
   ```tsx
   // Novo componente mostrando itens aguardando teste vazão
   <QueueStatus />
   ```

3. **Separar métricas** em cards distintos:
   - Card "Visão Computacional" 
   - Card "Teste de Vazão"
   - Card "Resultado Final"

### Dashboard Simples - Mantido

- **Nenhuma alteração necessária** 
- Continua usando `/api/dashboard/*` 
- Automaticamente passa a receber apenas aprovações duplas

---

## Configuração da Serial (FIFO)

A correlação imagem ↔ vazão acontece automaticamente via:

```python
# backend-middleware/controllers/serial_controller.py
def pedal_start():
    # Busca resultado capilar mais recente (30s)
    recent = capilar_result_service.get_all()
    latest = recent[0] 
    # Associa timer ao resultado se < 30s
    if (datetime.utcnow() - latest.created_at) <= timedelta(seconds=30):
        flow_timer_start(latest.id)
```

```python 
def _notify_main_api_flow_result():
    # Vincula resultado vazão ao item SEM flow_result mais antigo (FIFO)
    q = db.query(Inspection).filter(Inspection.flow_result.is_(None))
    row = q.order_by(Inspection.timestamp_fim.asc()).first()
    row.flow_result = resultado  # APROVADO/REPROVADO
```

---

## Resumo dos Benefícios

✅ **Frontend Principal**: Visibilidade total da operação (visão + vazão separados)  
✅ **Dashboard Simples**: KPIs precisos (só contabiliza produtos realmente acabados)  
✅ **Fila FIFO**: Correlação automática e confiável entre testes  
✅ **Rastreabilidade**: Cada imagem tem correspondência exata com teste vazão  
✅ **Escalabilidade**: Lógica funciona mesmo com múltiplas câmeras  
