#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Script compatível com Windows para executar testes sem problemas de encoding.
Remove emojis problemáticos em tempo de execução.
"""

import sys
import os
import subprocess
import locale
from pathlib import Path

# Configurar encoding para compatibilidade Windows
if sys.platform == 'win32':
    import codecs
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
    sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')

def run_safe_command(cmd_list, description):
    """Executa comando de forma segura no Windows"""
    print(f"EXECUTANDO: {description}")
    print(f"COMANDO: {' '.join(cmd_list)}")
    print("-" * 50)
    
    try:
        # Usar PYTHONIOENCODING para forçar UTF-8
        env = os.environ.copy()
        env['PYTHONIOENCODING'] = 'utf-8'
        env['PYTHONUTF8'] = '1'
        
        project_root = Path(__file__).resolve().parents[1]

        result = subprocess.run(
            cmd_list, 
            cwd=str(project_root),
            env=env,
            encoding='utf-8',
            errors='replace'  # Substituir caracteres problemáticos
        )
        
        if result.returncode == 0:
            print(f"[OK] {description} - SUCESSO")
        else:
            print(f"[ERROR] {description} - FALHA (codigo: {result.returncode})")
            
        return result.returncode == 0
        
    except Exception as e:
        print(f"[EXCEPTION] Erro ao executar {description}: {e}")
        return False

def main():
    """Launcher seguro para Windows"""
    print("TuboVision Test Launcher (Versao Windows Safe)")
    print("=" * 60)
    print()
    
    # Verificar encoding
    print(f"Encoding do sistema: {locale.getpreferredencoding()}")
    print(f"PYTHONIOENCODING: {os.environ.get('PYTHONIOENCODING', 'NAO_DEFINIDO')}")
    print()
    
    commands = {
        '1': {
            'cmd': [sys.executable, 'tests/run_integration_tests.py'],
            'desc': 'Testes de integracao + relatorio'
        },
        '2': {
            'cmd': [sys.executable, 'populate_demo_data.py'],
            'desc': 'Popular dados de demonstracao'
        },
        '3': {
            'cmd': [sys.executable, 'validate_system.py'],
            'desc': 'Validar sistema'
        },
        '4': {
            'cmd': [sys.executable, 'tests/simulate_multi_instance.py'],
            'desc': 'Simular multi-instancia'
        },
        '5': {
            'cmd': [sys.executable, 'run_full_test.py'],
            'desc': 'Teste automatizado completo'
        }
    }
    
    while True:
        print("OPCOES DISPONIVEIS:")
        print("  1. Testes de integracao + relatorio")
        print("  2. Popular dados de demonstracao") 
        print("  3. Validar sistema")
        print("  4. Simular multi-instancia")
        print("  5. Teste automatizado completo")
        print("  0. Sair")
        print()
        
        choice = input("Digite sua escolha (0-5): ").strip()
        
        if choice == '0':
            print("Saindo...")
            break
            
        if choice in commands:
            cmd_info = commands[choice]
            print()
            success = run_safe_command(cmd_info['cmd'], cmd_info['desc'])
            
            if choice == '1' and success:
                # Tentar abrir relatório
                report_path = "tests/reports/test_report.html"
                if os.path.exists(report_path):
                    print(f"RELATORIO GERADO: {os.path.abspath(report_path)}")
                    try:
                        os.system(f'start {report_path}')  # Windows
                        print("RELATORIO ABERTO NO NAVEGADOR")
                    except:
                        print("ABRA MANUALMENTE O RELATORIO")
                        
            print("\nPressione Enter para continuar...")
            input()
            print()
        else:
            print("Opcao invalida!")

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\nBye!")
    except Exception as e:
        print(f"ERRO: {e}")
        input("Pressione Enter para sair...")