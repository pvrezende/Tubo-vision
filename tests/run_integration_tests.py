#!/usr/bin/env python3
"""Runner avancado para executar testes de integracao com relatorio DETALHADO."""

from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    report_dir = root / "tests" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)

    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    junit_report = report_dir / f"integration-report-{ts}.xml"
    friendly_report = report_dir / f"test_report-{ts}.html"
    current_report = report_dir / "test_report.html"

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "tests/integration",
        "-m",
        "integration",
        f"--junitxml={junit_report}",
        "-v",
        "-s",
        "--tb=short",
        "--capture=no",
        "--log-cli-level=INFO",
        "--log-cli-format=%(asctime)s [%(levelname)8s] %(name)s: %(message)s",
        "--log-cli-date-format=%Y-%m-%d %H:%M:%S",
        "--durations=10",
    ]

    print("🚀 Executando testes de integracao avancados...")
    print("📡 Capturando fluxos detalhados de requisicoes...")
    print("🧪 Comando:", " ".join(cmd))
    print("=" * 60)

    env = os.environ.copy()
    env["PYTEST_VERBOSE"] = "1"
    env["TUBOVISION_TEST_MODE"] = "detailed"

    process = subprocess.run(cmd, cwd=root, env=env)

    print("\n" + "=" * 60)
    print("📝 Gerando relatorio HTML detalhado...")

    friendly_cmd = [
        sys.executable,
        "tests/generate_friendly_report.py",
        str(junit_report),
        str(friendly_report),
    ]
    subprocess.run(friendly_cmd, cwd=root, env=env)

    try:
        if current_report.exists() or current_report.is_symlink():
            current_report.unlink()
        current_report.symlink_to(friendly_report.name)
    except OSError:
        shutil.copy2(friendly_report, current_report)

    print(f"✅ Relatorio detalhado salvo: {friendly_report}")
    print(f"🔗 Link permanente: {current_report}")
    print("\n📂 Para abrir o relatorio:")
    print(f"   - Navegador: file://{friendly_report.absolute()}")
    print(f"   - VS Code: code {friendly_report}")

    if junit_report.exists():
        junit_report.unlink()

    print("\n📌 RESULTADO FINAL:")
    if process.returncode == 0:
        print("   ✅ TODOS OS TESTES PASSARAM!")
        print("   ✅ Sistema validado e funcionando")
    else:
        print("   ❌ ALGUNS TESTES FALHARAM")
        print("   ℹ️ Verifique o relatorio HTML para detalhes")

    print("\n🌐 Links do sistema (apos testes):")
    print("   - Dashboard principal: http://localhost:8082")
    print("   - Frontend antigo: DESATIVADO (porta 5173)")
    print("   - API: http://localhost:8000/docs")
    print("   - Middleware: http://localhost:8001")

    return process.returncode


if __name__ == "__main__":
    raise SystemExit(main())