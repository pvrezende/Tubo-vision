from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import os
from dotenv import load_dotenv

# Carregar variáveis de ambiente do arquivo .env
load_dotenv()

# Construir DATABASE_URL a partir das variáveis do .env
DB_HOST = os.getenv("DB_HOST")
DB_PORT = os.getenv("DB_PORT")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_NAME = os.getenv("DB_NAME")

DATABASE_URL = f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# Garantir que a URL seja construída corretamente


# Criar o engine do SQLAlchemy
if os.getenv("TUBOVISION_DB", "mysql") != "mysql":
    from elgin_db import elgin_url, connection_options
    DATABASE_URL = elgin_url()
engine = create_engine(DATABASE_URL, connect_args=connection_options() if os.getenv("TUBOVISION_DB") == "elgin" else {}, pool_pre_ping=True, hide_parameters=True)
if engine.dialect.name == "mssql":
    from sqlalchemy import text
    with engine.connect() as conn:
        if conn.scalar(text("SELECT HAS_PERMS_BY_NAME('dbo.vazao_results','OBJECT','INSERT')")) != 1:
            raise RuntimeError("Verificar dbo.vazao_results na Elgin")

# Criar a sessão do banco de dados
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base para os modelos
Base = declarative_base()