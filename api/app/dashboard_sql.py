"""SQL Server equivalents of dashboard views without DDL on the shared server."""
from sqlalchemy import text

_SOURCE = """(SELECT id, instance_id, turno, timestamp_fim, resultado, side,
    CAST(timestamp_fim AS date) AS data_inspecao,
    LEFT(CONVERT(char(8),timestamp_fim,108),2)+CHAR(58)+'00' AS hora,
    COALESCE(model_name,'SEM_MODELO') AS modelo, COALESCE(side,'SEM_LADO') AS lado,
    1 AS total_testado,
    CASE WHEN resultado='APROVADO' THEN 1 ELSE 0 END AS total_aprovado,
    CASE WHEN resultado='REPROVADO' THEN 1 ELSE 0 END AS total_reprovado,
    confidence*100.0 AS confianca_media_percentual,
    inspection_duration_ms AS tempo_medio_inspecao_ms, timestamp_fim AS ultima_inspecao,
    COALESCE(failure_category,'SEM_CATEGORIA') AS categoria_falha,
    COALESCE(NULLIF(LTRIM(RTRIM(failure_reason)),''),'SEM_MOTIVO_INFORMADO') AS motivo_falha
    FROM dbo.inspections {condition}) AS tv"""


def dashboard_sql(db, sql):
    if db.get_bind().dialect.name == "mssql":
        for view in ("resumo_inspecoes", "producao_horaria", "producao_por_lado",
                     "ultima_inspecao", "motivos_reprovacao"):
            condition = "WHERE resultado='REPROVADO'" if view == "motivos_reprovacao" else ""
            sql = sql.replace("vw_dashboard_" + view, _SOURCE.format(condition=condition))
        sql = sql.replace("LIMIT 1", "OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY")
    return text(sql)
