from sqlalchemy import Column, Integer, String, DateTime, Float, Text
from sqlalchemy.sql import func

from database import Base


class MysqlVazaoResult(Base):
    """Representa um resultado de vazão recebido da serial e armazenado no MySQL.

    A tabela no MySQL chama-se ``vazao_results``. Gravamos em SQLite com a
    tabela local ``capilar_results`` para compatibilidade, mas o padrão de
    persistência externa reflete o nome correto desta entidade (vazão).
    """

    __tablename__ = "vazao_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    resultado = Column(String(16), nullable=False, index=True)  # APROVADO/REPROVADO
    turno = Column(String(16), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now(), index=True)
