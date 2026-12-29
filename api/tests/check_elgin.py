from pathlib import Path
import os
from unittest.mock import patch,Mock
from app import routes,engineering,init_db
from app.elgin_db import elgin_url
from app.dashboard_sql import dashboard_sql
from sqlalchemy.dialects import mssql
from sqlalchemy import select
from app.models import OeeRegistry
for path in list(Path("app").glob("*.py"))+[Path("app/db.py")]:
 compile(path.read_bytes(),str(path),"exec")
with patch.dict(os.environ,TUBOVISION_DB="elgin", DB_NAME="sample", DB_USER="sample", DB_HOST="example.invalid", DB_PORT="1"),patch.object(Path,"read_text",return_value="test"):
 url=elgin_url()
 assert url.database=="sample" and url.drivername=="mssql+pytds"
db=Mock()
db.get_bind.return_value.dialect.name="mssql"
for v in ("resumo_inspecoes","producao_horaria","ultima_inspecao","motivos_reprovacao","producao_por_lado"):
 q=dashboard_sql(db,"SELECT * FROM vw_dashboard_"+v+" WHERE data_inspecao=:dia")
 assert set(q.compile(dialect=mssql.dialect()).params)=={"dia"}
 assert "dbo.inspections" in str(q)
print(select(OeeRegistry).with_hint(OeeRegistry,"WITH (UPDLOCK, HOLDLOCK)",dialect_name="mssql").compile(dialect=mssql.dialect()))
print("OK")
