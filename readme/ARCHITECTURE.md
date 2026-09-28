# 🏗️ Arquitetura Multi-instância - TuboVision

## 🎯 Problema
Múltiplas instâncias UI precisam usar a mesma API sem conflitos e sem criar containers separados.

## ✅ Solução Recomendada: Multi-tenant com Instance ID

### 📊 Arquitetura Atual vs. Proposta

```
❌ ATUAL (problemático):
UI1 → http://localhost:8000/api/inspections
UI2 → http://localhost:8000/api/inspections  ← CONFLITO!
UI3 → http://localhost:8000/api/inspections

✅ PROPOSTA (multi-tenant):
UI1 → http://localhost:8000/api/inspections?instance_id=config-001
UI2 → http://localhost:8000/api/inspections?instance_id=config-002  
UI3 → http://localhost:8000/api/inspections?instance_id=config-003
```

### 🔄 Mudanças Necessárias

#### 1. **API Backend** (api/)
- Adicionar `instance_id` como parâmetro opcional
- Modificar queries do banco para filtrar por instância
- Manter compatibilidade com versão antiga

#### 2. **UI Instances** (ai_module/)
- Cada configuração tem seu próprio `instance_id`
- URL da API inclui o `instance_id` automaticamente
- Dados ficam separados logicamente

#### 3. **Dashboard** (dashboard/)
- Uma única instância que agrega dados de todas as instâncias
- Filtros para ver dados por instância específica
- Visão consolidada opcional

#### 4. **Database**
- Adicionar coluna `instance_id` nas tabelas relevantes
- Índices otimizados para queries por instância

## 🚀 Vantagens

✅ **Um único conjunto de containers**
✅ **Dados separados logicamente**  
✅ **Escalabilidade simples**
✅ **Dashboard consolidado**
✅ **Fácil manutenção**
✅ **Compatibilidade com versão atual**

## 📋 Implementação por Etapas

### Etapa 1: Backend API
```python
# Antes
POST /api/inspections
{"result": "OK", "timestamp": "..."}

# Depois  
POST /api/inspections?instance_id=config-001
{"result": "OK", "timestamp": "...", "instance_id": "config-001"}
```

### Etapa 2: Config Manager
```python
# Cada config tem sua URL personalizada
config = {
    "api_url": f"http://localhost:8000/api/inspections?instance_id={instance_id}",
    "instance_id": instance_id  # Para referência interna
}
```

### Etapa 3: Dashboard Multi-tenant
```javascript
// Dashboard pode mostrar todas as instâncias
const instances = await fetch('/api/instances');
const data = await fetch(`/api/inspections?instance_id=${selectedInstance}`);
```

## 🎨 Interface do Dashboard

```
┌─────────────────────────────────────────┐
│ TuboVision Dashboard                    │
├─────────────────────────────────────────┤
│ Instâncias: [Todas ▼] [Config-001] [002]│         
│                                         │
│ 📊 Estatísticas Consolidadas            │
│ ├─ Total Peças: 1,234                  │
│ ├─ Taxa OK: 94.5%                      │
│ └─ Instâncias Ativas: 3/5              │
│                                         │
│ 📈 Gráfico por Instância               │
│ ◉ Config-001  ○ Config-002  ○ Config-003│
└─────────────────────────────────────────┘
```

## 🔧 Migration Strategy

### Para sistemas existentes:
1. **Backward compatibility**: API aceita requests sem `instance_id` (usa 'default')
2. **Gradual migration**: Configs antigas funcionam normalmente
3. **Data migration**: Scripts para adicionar `instance_id` aos dados existentes

## 💡 Alternativas Consideradas

| Abordagem               | Containers | Complexidade | Escalabilidade |
|------------------------|------------|--------------|----------------|
| ❌ Container por instância | N×3        | Alta         | Baixa          |
| ✅ Multi-tenant API       | 3          | Baixa        | Alta           |
| 🔄 Microservices         | N+3        | Muito Alta   | Muito Alta     |

## 📝 Próximos Passos

1. ✅ Modificar config_manager para incluir instance_id na URL
2. 🔄 Atualizar API para aceitar instance_id  
3. 🔄 Adicionar coluna instance_id no banco
4. 🔄 Atualizar dashboard para multi-tenant
5. 🔄 Testes de integração

---
**Conclusão**: Multi-tenant é a abordagem mais simples e eficiente para o seu caso de uso.