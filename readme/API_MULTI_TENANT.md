# 🔧 Backend API - Modificações para Multi-tenant
# Exemplo de como modificar a API para suportar instance_id

## 📁 api/app/routes.py - ANTES (versão atual)

```python
@app.post("/api/inspections")
async def create_inspection(inspection: InspectionCreate, db: Session = Depends(get_db)):
    """Cria nova inspeção"""
    # Versão atual - sem separação por instância
    db_inspection = models.Inspection(
        result=inspection.result,
        timestamp=inspection.timestamp,
        confidence=inspection.confidence
    )
    db.add(db_inspection)
    db.commit()
    return {"status": "success", "id": db_inspection.id}
```

## ✅ api/app/routes.py - DEPOIS (multi-tenant)

```python
from fastapi import Query

@app.post("/api/inspections")
async def create_inspection(
    inspection: InspectionCreate, 
    db: Session = Depends(get_db),
    instance_id: str = Query(default="default", description="ID da instância UI")
):
    """Cria nova inspeção - suporte multi-tenant"""
    
    # ✅ Valida instance_id
    if not instance_id or len(instance_id) < 3:
        raise HTTPException(status_code=400, detail="instance_id inválido")
    
    # ✅ Salva com instance_id
    db_inspection = models.Inspection(
        result=inspection.result,
        timestamp=inspection.timestamp,
        confidence=inspection.confidence,
        instance_id=instance_id  # ← NOVA COLUNA
    )
    db.add(db_inspection)
    db.commit()
    
    return {
        "status": "success", 
        "id": db_inspection.id,
        "instance_id": instance_id
    }

@app.get("/api/inspections")
async def get_inspections(
    db: Session = Depends(get_db),
    instance_id: str = Query(default=None, description="Filtrar por instância"),
    limit: int = Query(default=100, le=1000)
):
    """Lista inspeções - com filtro por instância"""
    
    query = db.query(models.Inspection)
    
    # ✅ Filtra por instância se especificado
    if instance_id:
        query = query.filter(models.Inspection.instance_id == instance_id)
    
    inspections = query.order_by(models.Inspection.timestamp.desc()).limit(limit).all()
    
    return {
        "inspections": inspections,
        "filter": {"instance_id": instance_id},
        "count": len(inspections)
    }
```

## 🗄️ Database Migration

```sql
-- Adiciona coluna instance_id nas tabelas existentes
ALTER TABLE inspections ADD COLUMN instance_id VARCHAR(50) DEFAULT 'default';
ALTER TABLE results ADD COLUMN instance_id VARCHAR(50) DEFAULT 'default';

-- Índice para performance
CREATE INDEX idx_inspections_instance_id ON inspections(instance_id);
CREATE INDEX idx_results_instance_id ON results(instance_id);

-- Migra dados existentes
UPDATE inspections SET instance_id = 'default' WHERE instance_id IS NULL;
UPDATE results SET instance_id = 'default' WHERE instance_id IS NULL;
```

## 📊 Dashboard Multi-tenant

```javascript
// dashboard/src/api.js - ANTES
const API_BASE = 'http://localhost:8000/api';

export async function getInspections() {
    const response = await fetch(`${API_BASE}/inspections`);
    return response.json();
}

// dashboard/src/api.js - DEPOIS (multi-tenant)
const API_BASE = 'http://localhost:8000/api';

export async function getInspections(instanceId = null) {
    let url = `${API_BASE}/inspections`;
    if (instanceId) {
        url += `?instance_id=${instanceId}`;
    }
    const response = await fetch(url);
    return response.json();
}

export async function getInstances() {
    // Nova função para listar todas as instâncias ativas
    const response = await fetch(`${API_BASE}/instances`);
    return response.json();
}
```

## 🔄 Compatibilidade com Versão Atual

A modificação é **backward compatible**:
- Requests antigos sem `instance_id` → usam 'default'
- Dados existentes → migrados para instance_id='default'  
- UIs antigas → continuam funcionando normalmente

## 🚀 Próximos Passos

1. ✅ Config Manager atualizado (feito)
2. 🔄 Modificar API backend (api/app/routes.py)
3. 🔄 Adicionar migration do banco (instance_id column)
4. 🔄 Atualizar dashboard para multi-tenant
5. 🔄 Testes de integração

## 💡 Resultado Final

```
UI Instância 1 → POST /api/inspections?instance_id=a1b2c3d4
UI Instância 2 → POST /api/inspections?instance_id=e5f6g7h8  
UI Instância 3 → POST /api/inspections?instance_id=i9j0k1l2

Dashboard → GET /api/inspections (vê todas)
Dashboard → GET /api/inspections?instance_id=a1b2c3d4 (filtra por instância)
```

✅ **Solução elegante, simples e escalável!**