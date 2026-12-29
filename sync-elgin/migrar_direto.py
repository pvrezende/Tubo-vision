"""One-time migration from the production MySQL snapshot. No writes to the source."""
import gzip
import os
import json
import pytds
from sqlalchemy import URL, create_engine
from app.db import engine
DB_USER, DB_PASSWORD = os.environ["SOURCE_USER"], os.environ["SOURCE_PASSWORD"]

source = create_engine(URL.create("mysql+pymysql",host=os.environ["SOURCE_HOST"],database=os.environ["SOURCE_NAME"],
                                 username=DB_USER,password=DB_PASSWORD,query={"charset":"utf8mb4"}))
keys = {"inspections":["instance_id","item_id","timestamp_fim","evidence_path"],
        "machine_state_periods":["id"],"oee_registry":["id"],"oee_revisions":["id"],
        "line_runtime_status":["instance_id"]}

def migrate(name, dry=False):
    keep_id = keys[name] == ["id"]
    with source.connect() as src, engine.begin() as dst:
        sql = dst.exec_driver_sql
        if engine.dialect.name != 'mssql' or sql("SELECT DB_NAME()").scalar() != os.environ['DB_NAME']:
            raise RuntimeError('Destino incorreto')
        table = "dbo."+name
        columns = {r[0]:r[1] for r in sql("SELECT name,TYPE_NAME(user_type_id) FROM sys.columns WHERE object_id=object_id('"+table+"')")}
        if not keep_id:
            columns.pop("id")
        names = ",".join("["+x+"]" for x in columns)
        expected = src.exec_driver_sql("select count(*) from "+name).scalar()
        rows = src.execution_options(stream_results=True).exec_driver_sql("SELECT "+names.replace("[","`").replace("]","`")+" FROM "+name+" ORDER BY id").mappings()
        schema = ",".join(f"[{col}] {('nvarchar(max)' if 'char' in kind else kind)} 'strict $.{col}'" for col,kind in columns.items())
        projection = names.replace("[id]", "CONVERT(bigint,[id]) AS [id]")
        sql(f"SELECT TOP(0) {projection} INTO #stage FROM {table}")
        for batch in rows.partitions(1000):
            data = json.dumps([dict(r) for r in batch],default=lambda dt:dt.isoformat(),ensure_ascii=False,allow_nan=False)
            compressed = pytds.Binary(gzip.compress(data.encode("utf-16le"),compresslevel=2))
            sql(f"INSERT #stage ({names}) SELECT {names} FROM OPENJSON(CONVERT(nvarchar(max),DECOMPRESS(%s))) WITH ({schema})",(compressed,))
        if sql("SELECT COUNT_BIG(*) FROM #stage").scalar()!=expected:
            raise ValueError("Lote incompleto")
        key=" AND ".join(f"d.[{k}]=s.[{k}]" for k in keys[name])
        if name=="inspections" and sql("SELECT TOP 1 1 FROM #stage GROUP BY instance_id,item_id,timestamp_fim,evidence_path HAVING COUNT_BIG(*)>1").first():
            raise ValueError("Chave repetida")
        if dry:
            print(name,"staged",expected,flush=True)
            sql("DROP TABLE #stage")
            return
        before=sql(f"SELECT COUNT_BIG(*) FROM {table} WITH(TABLOCKX,HOLDLOCK)").scalar()
        if keep_id and name!='oee_registry':
            sql(f"SET IDENTITY_INSERT {table} ON")
        try:
            sql(f"INSERT {table} ({names}) SELECT {names} FROM #stage s WHERE NOT EXISTS (SELECT 1 FROM {table} d WHERE {key})")
        finally:
            if keep_id and name!='oee_registry':
                sql(f"SET IDENTITY_INSERT {table} OFF")
        if name=="line_runtime_status":
            update=",".join(f"[{k}]=s.[{k}]" for k in columns if k!="instance_id")
            sql(f"UPDATE d SET {update} FROM {table} d JOIN #stage s ON {key} WHERE d.updated_at < s.updated_at")
        count=sql(f"SELECT COUNT_BIG(*) FROM {table} d JOIN #stage s ON {key}").scalar()
        if count!=expected or sql(f"SELECT TOP 1 1 FROM (SELECT {names} FROM #stage EXCEPT SELECT {names} FROM {table}) diff").first():
            raise RuntimeError("Divergencia: "+name)
        after=sql(f"SELECT COUNT_BIG(*) FROM {table}").scalar()
        sql("DROP TABLE #stage")
    print(name, "source",expected,"before",before,"after",after,flush=True)

if __name__=='__main__':
    import sys
    for name in keys:
        migrate(name, dry='--apply' not in sys.argv)
