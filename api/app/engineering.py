import json
import uuid
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from .db import get_db
from .models import OeeRegistry, OeeRevision

router = APIRouter(prefix='/api/engineering')

class EngineeringChange(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, str_strip_whitespace=True)
    revision: int = Field(ge=0)
    kind: Literal['model','plan']
    responsible: str = Field(min_length=1,max_length=128)
    note: str = Field(min_length=1,max_length=2000)
    model: str = Field(min_length=1,max_length=64)
    cycle_seconds: float | None = Field(default=None,gt=0,le=86400)
    id: str | None = None
    side: Literal['A','B'] | None = None
    start: datetime | None = None
    end: datetime | None = None
    target: int | None = Field(default=None,gt=0,le=100000000)
    active: bool = True
    action: Literal['save','delete'] = 'save'
    password: str = Field(default='',max_length=256)
    password_confirmation: str = Field(default='',max_length=256)
    new_password: str = Field(default='',max_length=256)

def public_data(data):
    return {k:v for k,v in data.items() if k!='_credentials'}

def password_hash(password):
    salt=secrets.token_hex(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),600000).hex()
    return f'{salt}:{digest}'

def password_matches(password,encoded):
    salt,digest=encoded.split(':')
    actual=hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),600000).hex()
    return hmac.compare_digest(actual,digest)

def registry_data(db):
    row=db.get(OeeRegistry,1)
    return {'revision':row.revision,**public_data(json.loads(row.payload))} if row else {'revision':0}

@router.get('')
def get_engineering(db: Session=Depends(get_db)):
    return registry_data(db)

@router.get('/history')
def get_history(db: Session=Depends(get_db)):
    rows=db.query(OeeRevision).order_by(OeeRevision.id.desc()).limit(100).all()
    return [dict(revision=r.revision,responsible=r.responsible,note=r.note,created_at=r.created_at) for r in rows]

@router.get('/history/{revision}')
def get_revision(revision: int,db: Session=Depends(get_db)):
    row=db.query(OeeRevision).filter(OeeRevision.revision==revision).first()
    if not row: raise HTTPException(404,'Revisão não encontrada.')
    return dict(revision=row.revision,responsible=row.responsible,note=row.note,data=public_data(json.loads(row.payload)))

@router.post('')
def save_engineering(change: EngineeringChange,db: Session=Depends(get_db)):
    # One locked registry serializes overlap validation and writes across workers.
    row=db.query(OeeRegistry).filter(OeeRegistry.id==1).with_hint(OeeRegistry, 'WITH (UPDLOCK, HOLDLOCK)', dialect_name='mssql').with_for_update().one()
    if row.revision!=change.revision:
        raise HTTPException(409,'Cadastro atualizado por outra sessão. Recarregue antes de salvar.')
    data=json.loads(row.payload)
    models=data.setdefault('models',{})
    plans=data.setdefault('plans',[])
    revision=row.revision+1
    existing=models.get(change.model) if change.kind=='model' else next((p for p in plans if p['id']==change.id),None)
    if (change.id or change.action=='delete') and existing is None:
        raise HTTPException(404,'Cadastro não encontrado.')
    record_id=change.model if change.kind=='model' else (change.id or str(uuid.uuid4()))
    credentials=data.setdefault('_credentials',{})
    key=f'{change.kind}:{record_id}'
    encoded=credentials.get(key)
    if existing is not None:
        valid=password_matches(change.password,encoded) if encoded else hmac.compare_digest(change.password.encode(),b'123')
        if not valid: raise HTTPException(403,'Senha incorreta. O cadastro não foi alterado.')
    elif not change.password or change.password!=change.password_confirmation:
        raise HTTPException(400,'Defina e confirme a senha do novo cadastro.')
    if change.new_password and change.new_password!=change.password_confirmation:
        raise HTTPException(400,'A confirmação da nova senha não confere.')
    credentials[key]=password_hash(change.new_password or change.password) if change.new_password or not encoded else encoded
    if change.action=='delete':
        existing.update(deleted=True,active=False,revision=revision)
    elif change.kind=='model':
        if change.cycle_seconds is None: raise HTTPException(400,'Informe ciclo ideal em segundos por peça.')
        models[change.model]=dict(model=change.model,cycle_seconds=change.cycle_seconds,revision=revision)
    else:
        if not all((change.start,change.end,change.side,change.target)):
            raise HTTPException(400,'Informe lado, início, fim e meta em peças.')
        if change.start.tzinfo or change.end.tzinfo:
            raise HTTPException(400,'Informe horários locais de Manaus, sem offset.')
        if not timedelta(0)<change.end-change.start<=timedelta(days=1):
            raise HTTPException(400,'O intervalo deve ser positivo e ter no máximo 24 horas.')
        existing=next((p for p in plans if p['id']==change.id),None)
        if change.id and existing is None: raise HTTPException(404,'Planejamento não encontrado.')
        standard=models.get(change.model,{})
        cycle=change.cycle_seconds or (standard.get('cycle_seconds') if not standard.get('deleted') else None)
        if not cycle: raise HTTPException(400,'Cadastre o ciclo do modelo ou informe o ciclo deste plano.')
        for p in plans:
            if change.active and p.get('active',True) and p['id']!=change.id and p['side']==change.side:
                if change.start<datetime.fromisoformat(p['end']) and change.end>datetime.fromisoformat(p['start']):
                    raise HTTPException(409,'Existe planejamento sobreposto nesse lado. Ajuste ou cancele o intervalo anterior.')
        plan=dict(id=record_id,side=change.side,model=change.model,
            start=change.start.isoformat(),end=change.end.isoformat(),target=change.target,
            cycle_seconds=cycle,active=change.active,revision=revision,responsible=change.responsible,note=change.note)
        if existing: plans[plans.index(existing)]=plan
        else: plans.append(plan)
    row.revision=revision
    row.payload=json.dumps(data,ensure_ascii=False)
    audit_note=f'{"Exclusão" if change.action=="delete" else "Cadastro / edição"} · {change.kind} {record_id}: {change.note}'
    db.add(OeeRevision(revision=revision,responsible=change.responsible,note=audit_note,payload=json.dumps(public_data(data),ensure_ascii=False),
        created_at=datetime.now(ZoneInfo('America/Manaus')).replace(tzinfo=None)))
    db.commit()
    return {'revision':revision,**public_data(data)}
