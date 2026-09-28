#!/usr/bin/env python3
"""
TuboVision Test Launcher - Interface unificada para testes e relatórios
"""

import os
import sys
import subprocess
import webbrowser
from pathlib import Path


DASHBOARD_URL = "http://localhost:8082"
API_HEALTH_URL = "http://localhost:8000/health"
API_DOCS_URL = "http://localhost:8000/docs"
REPORT_API_URL = "http://localhost:9999/health"

# Frontend antigo desativado
# FRONTEND_OLD_URL = "http://localhost:5173"


def print_header():
    print("🔬 TuboVision Test Launcher")
    print("=" * 50)
    print("⚠️ Frontend antigo (5173) desativado")
    print(f"📊 Dashboard principal: {DASHBOARD_URL}")
    print()


def print_menu():
    print("Escolha uma opção:")
    print()
    print("📊 RELATÓRIOS:")
    print("  1. 🧪 Executar testes + gerar relatório detalhado")
    print("  2. 📋 Apenas gerar relatório (usar último XML)")
    print("  3. 🌐 Abrir último relatório no navegador")
    print("  4. 🚀 Iniciar API interativa para relatório")
    print()
    print("🏭 TESTES MULTI-INSTÂNCIA:")
    print("  5. 🎯 Teste automatizado completo")
    print("  6. 📊 Popular dados de demonstração")
    print("  7. 🔍 Validar sistema em tempo real")
    print("  8. 🏭 Simular múltiplas linhas de produção")
    print("  9. 🧹 Limpar dados de teste")
    print()
    print("🔧 UTILITÁRIOS:")
    print("  10. 📚 Abrir documentação (tests/README.md)")
    print("  11. 🌐 Abrir dashboard e APIs")
    print("  0. ❌ Sair")
    print()


def run_command(cmd, description, cwd=None):
    """Executa comando e mostra resultado."""
    print(f"🔄 {description}...")
    try:
        if cwd is None:
            cwd = Path(__file__).parent

        result = subprocess.run(cmd, cwd=cwd, shell=True)
        if result.returncode == 0:
            print(f"✅ {description} - Concluído!")
        else:
            print(f"❌ {description} - Falha (código: {result.returncode})")
        return result.returncode == 0
    except Exception as e:
        print(f"❌ Erro: {e}")
        return False


def find_latest_xml():
    """Encontra o XML mais recente."""
    reports_dir = Path("tests/reports")
    if not reports_dir.exists():
        return None

    xml_files = list(reports_dir.glob("integration-report-*.xml"))
    if not xml_files:
        return None

    return max(xml_files, key=lambda p: p.stat().st_mtime)


def open_in_browser(file_path):
    """Abre arquivo no navegador."""
    try:
        file_path = Path(file_path).absolute()
        if file_path.exists():
            webbrowser.open(f"file://{file_path}")
            print(f"🌐 Abrindo: {file_path}")
            return True
        else:
            print(f"❌ Arquivo não encontrado: {file_path}")
            return False
    except Exception as e:
        print(f"❌ Erro ao abrir navegador: {e}")
        return False


def open_url(url, label=None):
    """Abre uma URL no navegador."""
    try:
        webbrowser.open(url)
        if label:
            print(f"🌐 {label}: {url}")
        else:
            print(f"🌐 {url}")
        return True
    except Exception as e:
        print(f"❌ Erro ao abrir {url}: {e}")
        return False


def main():
    while True:
        print_header()
        print_menu()

        try:
            choice = input("Digite sua escolha: ").strip()
        except KeyboardInterrupt:
            print("\n👋 Até logo!")
            break

        print()

        if choice == "0":
            print("👋 Até logo!")
            break

        elif choice == "1":
            success = run_command(
                "python tests/run_integration_tests.py",
                "Executando testes de integração"
            )
            if success:
                latest_report = Path("tests/reports/test_report.html")
                if latest_report.exists():
                    print(f"📍 Relatório gerado: {latest_report}")
                    if input("🌐 Abrir relatório no navegador? (s/N): ").lower() == "s":
                        open_in_browser(latest_report)

        elif choice == "2":
            latest_xml = find_latest_xml()
            if latest_xml:
                output_html = Path("tests/reports/test_report.html")
                run_command(
                    f'python tests/generate_friendly_report.py "{latest_xml}" "{output_html}"',
                    "Gerando relatório HTML"
                )
                if output_html.exists():
                    print(f"📍 Relatório gerado: {output_html}")
                    if input("🌐 Abrir relatório? (s/N): ").lower() == "s":
                        open_in_browser(output_html)
            else:
                print("❌ Nenhum arquivo XML encontrado. Execute os testes primeiro.")

        elif choice == "3":
            latest_report = Path("tests/reports/test_report.html")
            if not open_in_browser(latest_report):
                print("💡 Execute os testes primeiro para gerar um relatório")

        elif choice == "4":
            print("🚀 Iniciando API interativa...")
            print(f"📡 Acesse: {REPORT_API_URL}")
            print("⏹️  Para parar: Ctrl+C")
            print()
            run_command(
                "python report_api_server.py",
                "API interativa"
            )

        elif choice == "5":
            run_command(
                "python run_full_test.py",
                "Executando teste automatizado completo"
            )

        elif choice == "6":
            run_command(
                "python populate_demo_data.py",
                "Populando dados de demonstração"
            )

        elif choice == "7":
            run_command(
                "python validate_system.py",
                "Validando sistema em tempo real"
            )

        elif choice == "8":
            print("🏭 Iniciando simulação multi-instância...")
            print("⏹️  Para parar: Ctrl+C")
            print(f"📊 Monitore via: {DASHBOARD_URL}")
            print()
            run_command(
                "python simulate_multi_instance.py",
                "Simulação de múltiplas linhas"
            )

        elif choice == "9":
            confirm = input("🗑️  Confirma limpeza de dados de teste? (s/N): ")
            if confirm.lower() == "s":
                run_command(
                    "python cleanup_instance_data.py",
                    "Limpando dados de teste"
                )
            else:
                print("Operação cancelada")

        elif choice == "10":
            doc_path = Path("tests/README.md")
            if doc_path.exists():
                if os.name == "nt":
                    os.system(f'start notepad "{doc_path}"')
                else:
                    os.system(f'open "{doc_path}"')
                print(f"📚 Abrindo documentação: {doc_path}")
            else:
                print("❌ Documentação não encontrada")

        elif choice == "11":
            urls = [
                (DASHBOARD_URL, "Dashboard principal"),
                (API_HEALTH_URL, "API health"),
                (API_DOCS_URL, "API docs"),
            ]

            print("🌐 Abrindo dashboard e APIs...")
            for url, label in urls:
                open_url(url, label)

            print("⚠️ Frontend antigo (5173): DESATIVADO")
            print("💡 Certifique-se que os serviços estão rodando")

        else:
            print("❌ Opção inválida. Digite um número da lista.")

        print()
        input("Pressione Enter para continuar...")
        print()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n👋 Até logo!")
    except Exception as e:
        print(f"\n❌ Erro inesperado: {e}")
        sys.exit(1)