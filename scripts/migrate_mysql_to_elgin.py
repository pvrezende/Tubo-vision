"""Migra os dados locais do TuboVision (MySQL Docker) para o SQL Server da Elgin."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import MetaData, Table, create_engine, func, select


ROOT = Path(__file__).resolve().parents[1]
TABLES = ("inspections", "line_runtime_status", "machine_state_periods")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target-env",
        type=Path,
        default=ROOT / "api" / ".env.elgin",
        help="Arquivo local com as credenciais do SQL Server da Elgin.",
    )
    parser.add_argument(
        "--source-url",
        default="mysql+pymysql://root:root@localhost:3308/capilar_inspecao?charset=utf8mb4",
        help="URL do banco MySQL local do TuboVision.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Compara as quantidades de registros sem criar ou alterar dados.",
    )
    return parser.parse_args()


def make_target_url() -> str:
    dialect = os.environ.get("DB_DIALECT", "").lower()
    if dialect not in {"mssql", "sqlserver", "sql_server"}:
        raise RuntimeError("DB_DIALECT deve ser mssql no arquivo de destino.")

    required = ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError("Campos ausentes no arquivo de destino: " + ", ".join(missing))

    return (
        "mssql+pymssql://"
        f"{quote_plus(os.environ['DB_USER'])}:{quote_plus(os.environ['DB_PASSWORD'])}@"
        f"{os.environ['DB_HOST']}:{os.environ['DB_PORT']}/"
        f"{quote_plus(os.environ['DB_NAME'])}"
    )


def create_schema(target_engine) -> None:
    sys.path.insert(0, str(ROOT))
    from api.app import init_db
    from api.app.models import Base

    # A rotina da API é reutilizada para manter tabelas e visões alinhadas ao sistema.
    init_db.engine = target_engine
    init_db.Base = Base
    init_db.ensure_tables()


def migrate_table(source_engine, target_engine, name: str) -> int:
    source_table = Table(name, MetaData(), autoload_with=source_engine)
    target_table = Table(name, MetaData(), autoload_with=target_engine)

    with source_engine.connect() as source_conn:
        rows = [dict(row) for row in source_conn.execute(select(source_table)).mappings()]

    with target_engine.begin() as target_conn:
        current = target_conn.execute(select(func.count()).select_from(target_table)).scalar_one()
        if current:
            raise RuntimeError(
                f"O destino já possui {current} registro(s) em {name}; migração cancelada para não duplicar dados."
            )

        if not rows:
            return 0

        # IDs são gerados pelo SQL Server; as tabelas não possuem relações por ID.
        for row in rows:
            row.pop("id", None)
        target_conn.execute(target_table.insert(), rows)

    return len(rows)


def table_count(engine, name: str) -> int:
    table = Table(name, MetaData(), autoload_with=engine)
    with engine.connect() as conn:
        return int(conn.execute(select(func.count()).select_from(table)).scalar_one())


def main() -> int:
    args = parse_args()
    target_env = args.target_env.resolve()
    if not target_env.is_file():
        raise RuntimeError(f"Arquivo de destino não encontrado: {target_env}")

    load_dotenv(target_env, override=True)
    source_engine = create_engine(args.source_url, pool_pre_ping=True)
    target_engine = create_engine(make_target_url(), pool_pre_ping=True)

    try:
        with source_engine.connect() as conn:
            conn.execute(select(1))
        with target_engine.connect() as conn:
            conn.execute(select(1))

        if args.verify_only:
            all_equal = True
            for table in TABLES:
                source_count = table_count(source_engine, table)
                target_count = table_count(target_engine, table)
                equal = source_count == target_count
                all_equal = all_equal and equal
                print(
                    f"{table}: local={source_count}, Elgin={target_count} "
                    f"{'OK' if equal else 'DIVERGENTE'}"
                )
            return 0 if all_equal else 2

        create_schema(target_engine)
        print("Estrutura criada no SQL Server da Elgin.")
        for table in TABLES:
            migrated = migrate_table(source_engine, target_engine, table)
            print(f"{table}: {migrated} registro(s) migrado(s).")
        print("Migração concluída com sucesso.")
        return 0
    finally:
        source_engine.dispose()
        target_engine.dispose()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Migração não concluída: {exc}", file=sys.stderr)
        raise SystemExit(1)
