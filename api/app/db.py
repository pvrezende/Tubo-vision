from .elgin_db import elgin_url, connection_options
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from .config import DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME, DB_ECHO

class Base(DeclarativeBase):
    pass

def make_db_url():
    remote = elgin_url()
    if remote is not None:
        return remote
    # PyMySQL driver
    return f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4"

engine = create_engine(make_db_url(), connect_args=connection_options(), echo=DB_ECHO, hide_parameters=True, pool_pre_ping=True, pool_recycle=3600)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
