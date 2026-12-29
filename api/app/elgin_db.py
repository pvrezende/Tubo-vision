"""Direct SQL Server configuration for the API and serial middleware."""
import os
from pathlib import Path

from sqlalchemy import URL, inspect, text


def elgin_url():
    mode = os.getenv("TUBOVISION_DB", "mysql")
    if mode == "mysql":
        return None
    if mode != "elgin":
        raise ValueError("TUBOVISION_DB invalido")
    password = Path("/run/secrets/elgin_password").read_text(encoding="utf-8-sig").rstrip("\r\n")
    if not password:
        raise ValueError("Credencial Elgin vazia")
    return URL.create("mssql+pytds", username=os.environ["DB_USER"], password=password,
                      host=os.environ["DB_HOST"], port=int(os.environ["DB_PORT"]), database=os.environ["DB_NAME"])


def connection_options():
    if os.getenv("TUBOVISION_DB") != "elgin":
        return {}
    import hashlib
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    path = "/run/secrets/elgin_cert"
    pem = Path(path).read_bytes()
    cert = x509.load_pem_x509_certificate(pem)
    expected = os.environ["ELGIN_CERT_SHA256"].strip().lower()
    if (hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest() != expected or
            pem.strip().replace(b"\r", b"") != cert.public_bytes(Encoding.PEM).strip()):
        raise RuntimeError("Certificado da Elgin divergente")
    # Only this self-signed leaf is trusted. Its CN has no IP address.
    return dict(cafile=path, validate_host=False, enc_login_only=False,
                login_timeout=8, timeout=90, appname="TuboVision")


def validate_target(engine, metadata):
    # No CREATE, ALTER, data normalization or automatic local fallback here.
    with engine.connect() as conn:
        if conn.scalar(text("SELECT DB_NAME()")) != os.environ["DB_NAME"]:
            raise RuntimeError("Banco de destino incorreto")
        inspector = inspect(conn)
        for table in metadata.sorted_tables:
            if not inspector.has_table(table.name, schema="dbo"):
                raise RuntimeError(f"Tabela ausente: dbo.{table.name}")
            cols = {c["name"]: c for c in inspector.get_columns(table.name, schema="dbo")}
            missing = set(table.columns.keys()) - cols.keys()
            if missing:
                raise RuntimeError(f"{table.name}: colunas ausentes {sorted(missing)}")
            for action in ("SELECT", "INSERT", "UPDATE") if table.name in (
                "line_runtime_status", "machine_state_periods", "oee_registry", "inspections"
            ) else ("SELECT", "INSERT"):
                allowed = conn.scalar(text("SELECT HAS_PERMS_BY_NAME(:obj,'OBJECT',:action)"),
                                      {"obj": "dbo." + table.name, "action": action})
                if allowed != 1:
                    raise RuntimeError(f"Sem {action} em dbo.{table.name}")
        if "oee_registry" in metadata.tables and not conn.scalar(
                text("SELECT COUNT(*) FROM dbo.oee_registry WHERE id=1")):
            raise RuntimeError("Migrar o cadastro OEE antes de ativar")
