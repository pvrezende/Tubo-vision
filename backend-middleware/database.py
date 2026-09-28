from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import os
from urllib.parse import quote_plus
from dotenv import load_dotenv

# Carregar variáveis de ambiente do arquivo .env
load_dotenv()

# Construir DATABASE_URL a partir das variáveis do .env.
DB_HOST = os.getenv("DB_HOST")
DB_PORT = os.getenv("DB_PORT")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_NAME = os.getenv("DB_NAME")

DB_DIALECT = os.getenv("DB_DIALECT", "mysql").lower()

if DB_DIALECT in {"mssql", "sqlserver", "sql_server"}:
    DATABASE_URL = (
        "mssql+pymssql://"
        f"{quote_plus(DB_USER or '')}:{quote_plus(DB_PASSWORD or '')}@"
        f"{DB_HOST}:{DB_PORT}/{quote_plus(DB_NAME or '')}"
    )
else:
    DATABASE_URL = f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# Criar o engine do SQLAlchemy
engine = create_engine(DATABASE_URL, pool_pre_ping=True)

# Criar a sessão do banco de dados
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base para os modelos
Base = declarative_base()
