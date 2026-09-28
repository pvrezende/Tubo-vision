import logging
import time

from sqlalchemy import text

from . import models  # noqa: F401
from .db import Base, engine


logger = logging.getLogger(__name__)


def wait_for_db(max_attempts: int = 30, delay: float = 1.0) -> None:
    """
    Aguarda o MySQL aceitar conexões.

    Isso é necessário principalmente quando a API e o banco sobem juntos pelo
    Docker Compose.
    """
    for attempt in range(1, max_attempts + 1):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception as exc:
            if attempt == max_attempts:
                logger.exception(
                    "MySQL não ficou disponível após %s tentativas.",
                    max_attempts,
                )
                raise

            logger.warning(
                "MySQL ainda indisponível (%s/%s): %s",
                attempt,
                max_attempts,
                exc,
            )
            time.sleep(delay)


def ensure_tables() -> None:
    """
    Cria as tabelas inexistentes e atualiza estruturas legadas.

    `Base.metadata.create_all()` cria a nova tabela `line_runtime_status`, mas
    não adiciona colunas em uma tabela `inspections` que já exista. Por isso,
    uma migração leve e idempotente é executada logo depois.
    """
    wait_for_db()
    Base.metadata.create_all(bind=engine)
    _migrate_inspections_columns_if_needed()
    _migrate_line_runtime_status_columns_if_needed()
    _ensure_dashboard_views()
    # machine_state_periods é criada automaticamente pelo create_all acima.
    _normalize_legacy_inspection_data()


def _table_exists(conn, table_name: str) -> bool:
    schema_expression = "SCHEMA_NAME()" if engine.dialect.name == "mssql" else "DATABASE()"
    value = conn.execute(
        text(
            f"""
            SELECT COUNT(*)
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = {schema_expression}
              AND TABLE_NAME = :table_name
            """
        ),
        {"table_name": table_name},
    ).scalar()

    return bool(value)


def _get_columns(conn, table_name: str) -> set[str]:
    schema_expression = "SCHEMA_NAME()" if engine.dialect.name == "mssql" else "DATABASE()"
    rows = conn.execute(
        text(
            f"""
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = {schema_expression}
              AND TABLE_NAME = :table_name
            """
        ),
        {"table_name": table_name},
    )

    return {str(row[0]) for row in rows}


def _get_indexes(conn, table_name: str) -> set[str]:
    if engine.dialect.name == "mssql":
        rows = conn.execute(
            text(
                """
                SELECT i.name
                FROM sys.indexes AS i
                INNER JOIN sys.tables AS t ON t.object_id = i.object_id
                INNER JOIN sys.schemas AS s ON s.schema_id = t.schema_id
                WHERE s.name = SCHEMA_NAME()
                  AND t.name = :table_name
                  AND i.name IS NOT NULL
                """
            ),
            {"table_name": table_name},
        )
        return {str(row[0]) for row in rows}

    rows = conn.execute(
        text(
            """
            SELECT DISTINCT INDEX_NAME
            FROM INFORMATION_SCHEMA.STATISTICS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = :table_name
            """
        ),
        {"table_name": table_name},
    )

    return {str(row[0]) for row in rows}


def _add_column_if_missing(
    conn,
    table_name: str,
    columns: set[str],
    column_name: str,
    definition: str,
) -> None:
    if column_name in columns:
        return

    conn.execute(
        text(
            f"ALTER TABLE `{table_name}` "
            f"ADD COLUMN `{column_name}` {definition}"
        )
    )
    columns.add(column_name)
    logger.info(
        "Coluna criada: %s.%s",
        table_name,
        column_name,
    )


def _add_index_if_missing(
    conn,
    table_name: str,
    indexes: set[str],
    index_name: str,
    column_name: str,
) -> None:
    if index_name in indexes:
        return

    conn.execute(
        text(
            f"ALTER TABLE `{table_name}` "
            f"ADD INDEX `{index_name}` (`{column_name}`)"
        )
    )
    indexes.add(index_name)
    logger.info(
        "Índice criado: %s.%s",
        table_name,
        index_name,
    )


def _migrate_inspections_columns_if_needed() -> None:
    """
    Adiciona os campos da Etapa 2 à tabela `inspections`.

    A migração pode ser executada várias vezes com segurança. Colunas e índices
    já existentes são preservados.
    """
    with engine.begin() as conn:
        if not _table_exists(conn, "inspections"):
            return

        columns = _get_columns(conn, "inspections")
        indexes = _get_indexes(conn, "inspections")

        column_definitions = {
            # Compatibilidade de versões anteriores
            "instance_id": "VARCHAR(64) NOT NULL DEFAULT 'default'",
            "flow_result": "VARCHAR(16) NULL",
            "capilar_result": "VARCHAR(16) NULL",

            # Métricas e diagnóstico
            "inspection_duration_ms": "DOUBLE NULL",
            "failure_category": "VARCHAR(64) NULL",
            "failure_reason": "TEXT NULL",

            # Modelo
            "model_name": "VARCHAR(64) NULL",

            # Linha e lado
            "line_number": "INT NULL",
            "line_name": "VARCHAR(128) NULL",
            "side": "VARCHAR(16) NULL",

            # Câmera
            "camera_id": "VARCHAR(64) NULL",
            "camera_index": "INT NULL",

            # Operador
            "operator_id": "VARCHAR(64) NULL",
            "operator_name": "VARCHAR(128) NULL",

            # Máquina
            "machine_ip": "VARCHAR(64) NULL",
        }

        for column_name, definition in column_definitions.items():
            _add_column_if_missing(
                conn=conn,
                table_name="inspections",
                columns=columns,
                column_name=column_name,
                definition=definition,
            )

        indexed_columns = {
            "instance_id": "ix_inspections_instance_id",
            "flow_result": "ix_inspections_flow_result",
            "capilar_result": "ix_inspections_capilar_result",
            "failure_category": "ix_inspections_failure_category",
            "model_name": "ix_inspections_model_name",
            "line_number": "ix_inspections_line_number",
            "side": "ix_inspections_side",
            "camera_id": "ix_inspections_camera_id",
            "operator_id": "ix_inspections_operator_id",
        }

        for column_name, index_name in indexed_columns.items():
            _add_index_if_missing(
                conn=conn,
                table_name="inspections",
                indexes=indexes,
                index_name=index_name,
                column_name=column_name,
            )


def _migrate_line_runtime_status_columns_if_needed() -> None:
    """Adiciona, de forma idempotente, a telemetria da Etapa 4."""
    with engine.begin() as conn:
        if not _table_exists(conn, "line_runtime_status"):
            return

        columns = _get_columns(conn, "line_runtime_status")

        column_definitions = {
            "camera_backend": "VARCHAR(64) NULL",
            "camera_frame_age_sec": "DOUBLE NULL",
            "camera_capture_fps": "DOUBLE NULL",
            "camera_preview_fps": "DOUBLE NULL",
            "camera_buffer_len": "INT NULL",
            "camera_dropped_frames": "INT NULL",
            "camera_read_failure_count": "INT NULL",
            "camera_consecutive_failures": "INT NULL",
            "camera_last_read_elapsed_ms": "DOUBLE NULL",
            "camera_average_read_elapsed_ms": "DOUBLE NULL",
            "camera_recovery_attempts": "INT NULL",
            "camera_recovery_failure_count": "INT NULL",
            "camera_last_recovery_ts": "DOUBLE NULL",
            "camera_last_open_error": "TEXT NULL",
            "camera_status_reason": "TEXT NULL",
        }

        for column_name, definition in column_definitions.items():
            _add_column_if_missing(
                conn=conn,
                table_name="line_runtime_status",
                columns=columns,
                column_name=column_name,
                definition=definition,
            )


def _ensure_dashboard_views() -> None:
    """Cria as visões SQL usadas pela dashboard em bancos novos."""
    if engine.dialect.name == "mssql":
        _ensure_mssql_dashboard_views()
        return

    views = [
        """
        CREATE OR REPLACE VIEW vw_dashboard_resumo_inspecoes AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao, turno,
               COALESCE(model_name, 'SEM_MODELO') AS modelo, instance_id,
               COALESCE(line_number, 0) AS numero_linha,
               COALESCE(line_name, instance_id) AS nome_linha,
               COALESCE(side, 'SEM_LADO') AS lado,
               COUNT(*) AS total_testado,
               SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) AS total_aprovado,
               SUM(CASE WHEN resultado = 'REPROVADO' THEN 1 ELSE 0 END) AS total_reprovado,
               ROUND(SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) * 100, 2) AS eficiencia_percentual,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               ROUND(AVG(inspection_duration_ms), 2) AS tempo_medio_inspecao_ms,
               MIN(timestamp_fim) AS primeira_inspecao, MAX(timestamp_fim) AS ultima_inspecao
        FROM inspections
        WHERE resultado IN ('APROVADO', 'REPROVADO')
        GROUP BY CAST(timestamp_fim AS DATE), turno, COALESCE(model_name, 'SEM_MODELO'),
                 instance_id, COALESCE(line_number, 0), COALESCE(line_name, instance_id), COALESCE(side, 'SEM_LADO')
        """,
        """
        CREATE OR REPLACE VIEW vw_dashboard_producao_horaria AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao, DATE_FORMAT(timestamp_fim, '%H:00') AS hora, turno,
               COALESCE(model_name, 'SEM_MODELO') AS modelo, instance_id,
               COALESCE(line_number, 0) AS numero_linha, COALESCE(line_name, instance_id) AS nome_linha,
               COALESCE(side, 'SEM_LADO') AS lado, COUNT(*) AS total_testado,
               SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) AS total_aprovado,
               SUM(CASE WHEN resultado = 'REPROVADO' THEN 1 ELSE 0 END) AS total_reprovado,
               ROUND(SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) * 100, 2) AS eficiencia_percentual,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               ROUND(AVG(inspection_duration_ms), 2) AS tempo_medio_inspecao_ms,
               MIN(timestamp_fim) AS primeira_inspecao, MAX(timestamp_fim) AS ultima_inspecao
        FROM inspections WHERE resultado IN ('APROVADO', 'REPROVADO')
        GROUP BY CAST(timestamp_fim AS DATE), DATE_FORMAT(timestamp_fim, '%H:00'), turno,
                 COALESCE(model_name, 'SEM_MODELO'), instance_id, COALESCE(line_number, 0),
                 COALESCE(line_name, instance_id), COALESCE(side, 'SEM_LADO')
        """,
        """
        CREATE OR REPLACE VIEW vw_dashboard_ultima_inspecao AS
        SELECT id, item_id, track_id, timestamp_fim, CAST(timestamp_fim AS DATE) AS data_inspecao, turno,
               resultado, capilar_result, confidence, inspection_duration_ms, failure_category, failure_reason,
               COALESCE(model_name, 'SEM_MODELO') AS modelo, model_version, instance_id, line_number, line_name,
               side, camera_id, camera_index, operator_id, operator_name, machine_ip, evidence_path, source_mode, created_at
        FROM inspections
        """,
        """
        CREATE OR REPLACE VIEW vw_dashboard_producao_por_lado AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao, turno, COALESCE(model_name, 'SEM_MODELO') AS modelo,
               COALESCE(side, 'SEM_LADO') AS lado, COUNT(*) AS total_testado,
               SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) AS total_aprovado,
               SUM(CASE WHEN resultado = 'REPROVADO' THEN 1 ELSE 0 END) AS total_reprovado,
               ROUND(SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) * 100, 2) AS eficiencia_percentual,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               MIN(timestamp_fim) AS primeira_inspecao, MAX(timestamp_fim) AS ultima_inspecao
        FROM inspections WHERE resultado IN ('APROVADO', 'REPROVADO')
        GROUP BY CAST(timestamp_fim AS DATE), turno, COALESCE(model_name, 'SEM_MODELO'), COALESCE(side, 'SEM_LADO')
        """,
        """
        CREATE OR REPLACE VIEW vw_dashboard_motivos_reprovacao AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao, turno, COALESCE(model_name, 'SEM_MODELO') AS modelo,
               instance_id, COALESCE(line_number, 0) AS numero_linha, COALESCE(line_name, instance_id) AS nome_linha,
               COALESCE(side, 'SEM_LADO') AS lado, COALESCE(failure_category, 'SEM_CATEGORIA') AS categoria_falha,
               COALESCE(failure_reason, 'SEM_MOTIVO') AS motivo_falha, COUNT(*) AS total_reprovado,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               ROUND(AVG(inspection_duration_ms), 2) AS tempo_medio_inspecao_ms,
               MIN(timestamp_fim) AS primeira_ocorrencia, MAX(timestamp_fim) AS ultima_ocorrencia
        FROM inspections WHERE resultado = 'REPROVADO'
        GROUP BY CAST(timestamp_fim AS DATE), turno, COALESCE(model_name, 'SEM_MODELO'), instance_id,
                 COALESCE(line_number, 0), COALESCE(line_name, instance_id), COALESCE(side, 'SEM_LADO'),
                 COALESCE(failure_category, 'SEM_CATEGORIA'), COALESCE(failure_reason, 'SEM_MOTIVO')
        """,
    ]

    with engine.begin() as conn:
        for statement in views:
            conn.execute(text(statement))


def _ensure_mssql_dashboard_views() -> None:
    """Cria as visões da dashboard usando a sintaxe do SQL Server."""
    views = [
        """
        CREATE OR ALTER VIEW dbo.vw_dashboard_resumo_inspecoes AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao, turno,
               ISNULL(model_name, 'SEM_MODELO') AS modelo, instance_id,
               ISNULL(line_number, 0) AS numero_linha, ISNULL(line_name, instance_id) AS nome_linha,
               ISNULL(side, 'SEM_LADO') AS lado, COUNT(*) AS total_testado,
               SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) AS total_aprovado,
               SUM(CASE WHEN resultado = 'REPROVADO' THEN 1 ELSE 0 END) AS total_reprovado,
               ROUND(SUM(CASE WHEN resultado = 'APROVADO' THEN 1.0 ELSE 0 END) / NULLIF(COUNT(*), 0) * 100, 2) AS eficiencia_percentual,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               ROUND(AVG(inspection_duration_ms), 2) AS tempo_medio_inspecao_ms,
               MIN(timestamp_fim) AS primeira_inspecao, MAX(timestamp_fim) AS ultima_inspecao
        FROM dbo.inspections WHERE resultado IN ('APROVADO', 'REPROVADO')
        GROUP BY CAST(timestamp_fim AS DATE), turno, ISNULL(model_name, 'SEM_MODELO'), instance_id,
                 ISNULL(line_number, 0), ISNULL(line_name, instance_id), ISNULL(side, 'SEM_LADO')
        """,
        """
        CREATE OR ALTER VIEW dbo.vw_dashboard_producao_horaria AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao,
               CONVERT(VARCHAR(5), timestamp_fim, 108) + CHAR(58) + '00' AS hora, turno,
               ISNULL(model_name, 'SEM_MODELO') AS modelo, instance_id,
               ISNULL(line_number, 0) AS numero_linha, ISNULL(line_name, instance_id) AS nome_linha,
               ISNULL(side, 'SEM_LADO') AS lado, COUNT(*) AS total_testado,
               SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) AS total_aprovado,
               SUM(CASE WHEN resultado = 'REPROVADO' THEN 1 ELSE 0 END) AS total_reprovado,
               ROUND(SUM(CASE WHEN resultado = 'APROVADO' THEN 1.0 ELSE 0 END) / NULLIF(COUNT(*), 0) * 100, 2) AS eficiencia_percentual,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               ROUND(AVG(inspection_duration_ms), 2) AS tempo_medio_inspecao_ms,
               MIN(timestamp_fim) AS primeira_inspecao, MAX(timestamp_fim) AS ultima_inspecao
        FROM dbo.inspections WHERE resultado IN ('APROVADO', 'REPROVADO')
        GROUP BY CAST(timestamp_fim AS DATE), CONVERT(VARCHAR(5), timestamp_fim, 108), turno,
                 ISNULL(model_name, 'SEM_MODELO'), instance_id, ISNULL(line_number, 0),
                 ISNULL(line_name, instance_id), ISNULL(side, 'SEM_LADO')
        """,
        """
        CREATE OR ALTER VIEW dbo.vw_dashboard_ultima_inspecao AS
        SELECT id, item_id, track_id, timestamp_fim, CAST(timestamp_fim AS DATE) AS data_inspecao, turno,
               resultado, capilar_result, confidence, inspection_duration_ms, failure_category, failure_reason,
               ISNULL(model_name, 'SEM_MODELO') AS modelo, model_version, instance_id, line_number, line_name,
               side, camera_id, camera_index, operator_id, operator_name, machine_ip, evidence_path, source_mode, created_at
        FROM dbo.inspections
        """,
        """
        CREATE OR ALTER VIEW dbo.vw_dashboard_producao_por_lado AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao, turno, ISNULL(model_name, 'SEM_MODELO') AS modelo,
               ISNULL(side, 'SEM_LADO') AS lado, COUNT(*) AS total_testado,
               SUM(CASE WHEN resultado = 'APROVADO' THEN 1 ELSE 0 END) AS total_aprovado,
               SUM(CASE WHEN resultado = 'REPROVADO' THEN 1 ELSE 0 END) AS total_reprovado,
               ROUND(SUM(CASE WHEN resultado = 'APROVADO' THEN 1.0 ELSE 0 END) / NULLIF(COUNT(*), 0) * 100, 2) AS eficiencia_percentual,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               MIN(timestamp_fim) AS primeira_inspecao, MAX(timestamp_fim) AS ultima_inspecao
        FROM dbo.inspections WHERE resultado IN ('APROVADO', 'REPROVADO')
        GROUP BY CAST(timestamp_fim AS DATE), turno, ISNULL(model_name, 'SEM_MODELO'), ISNULL(side, 'SEM_LADO')
        """,
        """
        CREATE OR ALTER VIEW dbo.vw_dashboard_motivos_reprovacao AS
        SELECT CAST(timestamp_fim AS DATE) AS data_inspecao, turno, ISNULL(model_name, 'SEM_MODELO') AS modelo,
               instance_id, ISNULL(line_number, 0) AS numero_linha, ISNULL(line_name, instance_id) AS nome_linha,
               ISNULL(side, 'SEM_LADO') AS lado, ISNULL(failure_category, 'SEM_CATEGORIA') AS categoria_falha,
               ISNULL(failure_reason, 'SEM_MOTIVO') AS motivo_falha, COUNT(*) AS total_reprovado,
               ROUND(AVG(confidence) * 100, 2) AS confianca_media_percentual,
               ROUND(AVG(inspection_duration_ms), 2) AS tempo_medio_inspecao_ms,
               MIN(timestamp_fim) AS primeira_ocorrencia, MAX(timestamp_fim) AS ultima_ocorrencia
        FROM dbo.inspections WHERE resultado = 'REPROVADO'
        GROUP BY CAST(timestamp_fim AS DATE), turno, ISNULL(model_name, 'SEM_MODELO'), instance_id,
                 ISNULL(line_number, 0), ISNULL(line_name, instance_id), ISNULL(side, 'SEM_LADO'),
                 ISNULL(failure_category, 'SEM_CATEGORIA'), ISNULL(failure_reason, 'SEM_MOTIVO')
        """,
    ]
    with engine.begin() as conn:
        for statement in views:
            conn.execute(text(statement))


def _normalize_legacy_inspection_data() -> None:
    """
    Preenche campos novos usando dados antigos quando isso for seguro.

    Não apaga nem sobrescreve valores já preenchidos.
    """
    with engine.begin() as conn:
        if not _table_exists(conn, "inspections"):
            return

        columns = _get_columns(conn, "inspections")

        if {"capilar_result", "resultado"}.issubset(columns):
            conn.execute(
                text(
                    """
                    UPDATE inspections
                    SET capilar_result = resultado
                    WHERE capilar_result IS NULL
                      AND resultado IN ('APROVADO', 'REPROVADO')
                    """
                )
            )

        if {"model_name", "model_version"}.issubset(columns):
            conn.execute(
                text(
                    """
                    UPDATE inspections
                    SET model_name = model_version
                    WHERE model_name IS NULL
                      AND model_version IS NOT NULL
                      AND TRIM(model_version) <> ''
                    """
                )
            )

        if "instance_id" in columns:
            conn.execute(
                text(
                    """
                    UPDATE inspections
                    SET instance_id = 'default'
                    WHERE instance_id IS NULL
                       OR TRIM(instance_id) = ''
                    """
                )
            )


def main() -> None:
    ensure_tables()
    print("✅ Tabelas criadas e migrações aplicadas com sucesso.")


if __name__ == "__main__":
    main()
