#!/usr/bin/env python3
"""
Script para limpar dados de teste de instâncias específicas.

CUIDADO: Este script remove dados permanentemente!
"""

import requests
import json
import sys

API_BASE = "http://localhost:8000/api"

def listar_instancias_disponiveis():
    """Lista todas as instâncias que têm dados"""
    try:
        response = requests.get(f"{API_BASE}/inspections", timeout=10)
        if response.status_code == 200:
            inspections = response.json()
            instancias = set()
            for insp in inspections:
                if insp.get('instance_id'):
                    instancias.add(insp['instance_id'])
            
            if instancias:
                print("📋 Instâncias com dados:")
                for i, inst in enumerate(sorted(instancias), 1):
                    # Contar quantas inspeções por instância
                    inst_inspections = [x for x in inspections if x.get('instance_id') == inst]
                    print(f"  {i}. {inst} ({len(inst_inspections)} inspeções)")
                return sorted(instancias)
            else:
                print("ℹ️ Nenhuma instância com dados encontrada")
                return []
        else:
            print(f"❌ Erro ao buscar dados: HTTP {response.status_code}")
            return []
    except Exception as e:
        print(f"❌ Erro ao conectar API: {e}")
        return []

def contar_inspecoes_instancia(instance_id):
    """Conta quantas inspeções existem para uma instância"""
    try:
        response = requests.get(
            f"{API_BASE}/inspections", 
            params={"instance_id": instance_id},
            timeout=10
        )
        if response.status_code == 200:
            return len(response.json())
        return 0
    except:
        return 0

def main():
    print("🧹 Limpeza de Dados de Instâncias - TuboVision")
    print("="*50)
    print("⚠️  ATENÇÃO: Este script remove dados permanentemente!")
    print()
    
    # Verificar API
    try:
        requests.get(f"{API_BASE}/health", timeout=5)
    except:
        print("❌ API não está respondendo em localhost:8000")
        return
    
    # Listar instâncias disponíveis
    instancias = listar_instancias_disponiveis()
    
    if not instancias:
        return
    
    print()
    print("Opções:")
    print("  - Digite o nome da instância para limpar")
    print("  - Digite 'todas' para limpar todas as instâncias")
    print("  - Digite 'demo' para limpar apenas dados de demo")
    print("  - Enter para cancelar")
    
    escolha = input("\nEscolha: ").strip()
    
    if not escolha:
        print("Operação cancelada.")
        return
    
    instancias_para_limpar = []
    
    if escolha.lower() == 'todas':
        instancias_para_limpar = instancias
    elif escolha.lower() == 'demo':
        instancias_para_limpar = [inst for inst in instancias if 'demo' in inst.lower() or 'test' in inst.lower()]
    elif escolha in instancias:
        instancias_para_limpar = [escolha]
    else:
        print(f"❌ Instância '{escolha}' não encontrada")
        return
    
    if not instancias_para_limpar:
        print("ℹ️ Nenhuma instância selecionada para limpeza")
        return
    
    # Confirmar operação
    total_inspecoes = sum(contar_inspecoes_instancia(inst) for inst in instancias_para_limpar)
    
    print(f"\n⚠️  Isso vai remover:")
    for inst in instancias_para_limpar:
        count = contar_inspecoes_instancia(inst)
        print(f"   • {inst}: {count} inspeções")
    print(f"   Total: {total_inspecoes} inspeções")
    
    confirmacao = input("\nDigite 'CONFIRMAR' para prosseguir: ")
    if confirmacao != 'CONFIRMAR':
        print("Operação cancelada.")
        return
    
    print("\n🧹 Removendo dados...")
    
    # Nota: Como não temos endpoint de DELETE específico, 
    # este é um placeholder que mostra o que seria feito
    print("⚠️  Funcionalidade de limpeza não implementada na API")
    print("Para limpar dados manualmente:")
    print("1. Pare todos os serviços")
    print("2. Acesse o banco de dados")  
    print("3. Execute: DELETE FROM inspections WHERE instance_id IN (...)")
    print("4. Reinicie os serviços")
    
    # Se houvesse endpoint DELETE, seria algo assim:
    # for instance_id in instancias_para_limpar:
    #     try:
    #         response = requests.delete(
    #             f"{API_BASE}/inspections",
    #             params={"instance_id": instance_id}
    #         )
    #         if response.status_code == 200:
    #             print(f"✅ Dados de {instance_id} removidos")
    #         else:
    #             print(f"❌ Erro ao remover {instance_id}: {response.status_code}")
    #     except Exception as e:
    #         print(f"❌ Erro: {e}")

if __name__ == "__main__":
    main()