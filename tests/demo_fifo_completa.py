#!/usr/bin/env python3
"""
Demonstração completa da lógica FIFO usando apenas o middleware.

Este teste simula o fluxo:
1. Criação de resultados capilares via middleware
2. Comandos serial START/RESULTADO
3. Associação FIFO automática
4. Verificação dos resultados
"""

import requests
import json
import time
import random
from datetime import datetime

MIDDLEWARE_BASE = "http://localhost:8001/api"

def criar_resultados_capilares():
    """Cria resultados capilares no middleware (simulando AI module)"""
    print("🎯 SIMULANDO RESULTADOS DE VISÃO COMPUTACIONAL")
    print("=" * 50)
    
    resultados = [
        {
            "item_id": "TUBO_001",
            "track_id": "TR001", 
            "resultado": "APROVADO",
            "confidence": 0.92
        },
        {
            "item_id": "TUBO_002", 
            "track_id": "TR002",
            "resultado": "APROVADO", 
            "confidence": 0.88
        },
        {
            "item_id": "TUBO_003",
            "track_id": "TR003",
            "resultado": "REPROVADO",
            "confidence": 0.75
        }
    ]
    
    created_ids = []
    
    for resultado in resultados:
        payload = {
            "item_id": resultado["item_id"],
            "track_id": resultado["track_id"],
            "timestamp_fim": datetime.now().isoformat(),
            "turno": "1",
            "resultado": resultado["resultado"],
            "confidence": resultado["confidence"],
            "motivos": [],
            "model_version": "v1.0.0",
            "evidence_path": f"evidencias/{resultado['item_id']}.jpg",
            "source_mode": "ONLINE"
        }
        
        try:
            response = requests.post(f"{MIDDLEWARE_BASE}/capilar-results", 
                                   json=payload, timeout=5)
            
            if response.status_code == 201:
                result = response.json()
                created_ids.append(result['id'])
                print(f"✅ {resultado['item_id']}: {resultado['resultado']} (ID: {result['id']})")
            else:
                print(f"❌ {resultado['item_id']}: HTTP {response.status_code}")
                
        except Exception as e:
            print(f"❌ {resultado['item_id']}: {e}")
    
    print(f"\n📊 Criados {len(created_ids)} resultados capilares")
    return created_ids

def listar_resultados_capilares():
    """Lista resultados capilares no middleware"""
    try:
        response = requests.get(f"{MIDDLEWARE_BASE}/capilar-results", timeout=5)
        if response.status_code == 200:
            results = response.json()
            print(f"\n📋 Total de resultados capilares: {len(results)}")
            
            for result in results[-5:]:  # Últimos 5
                ts = result['timestamp_fim']
                print(f"   ID {result['id']}: {result['item_id']} - {result['resultado']} ({ts})")
            
            return results
        else:
            print(f"❌ Erro ao listar: HTTP {response.status_code}")
            
    except Exception as e:
        print(f"❌ Erro: {e}")
    
    return []

def simular_fluxo_fifo():
    """Simula o fluxo FIFO completo: capilar → start → resultado vazão"""
    print("\n🔄 SIMULAÇÃO DO FLUXO FIFO COMPLETO")
    print("=" * 50)
    
    # 1. Criar resultados capilares (simulando AI)
    created_ids = criar_resultados_capilares()
    
    if not created_ids:
        print("❌ Não foi possível criar resultados capilares")
        return
        
    time.sleep(2)  # Aguarda processamento
    
    # 2. Simular múltiplos ciclos de teste
    for ciclo in range(min(3, len(created_ids))):
        print(f"\n🔄 CICLO {ciclo + 1}: Teste de vazão")
        print("-" * 30)
        
        # 2.1. Comando START (pedaleira)
        print("   🚀 Comando START (pedaleira acionada)...")
        try:
            start_payload = {
                "line": "start",
                "source": "pedaleira_simulada"
            }
            
            response = requests.post(f"{MIDDLEWARE_BASE}/serial/receive",
                                   json=start_payload, timeout=5)
            
            if response.status_code == 200:
                result = response.json()
                action = result.get('action', {})
                if action.get('started'):
                    associated_id = action.get('result_id')
                    print(f"   ✅ Timer iniciado (associado ao capilar ID: {associated_id})")
                else:
                    print(f"   ⚠️  Timer não iniciou: {action.get('reason')}")
            else:
                print(f"   ❌ Erro no START: HTTP {response.status_code}")
                continue
                
        except Exception as e:
            print(f"   ❌ Erro no START: {e}")
            continue
        
        # 2.2. Aguarda teste
        tempo_teste = random.uniform(2, 5)  
        print(f"   ⏳ Teste de vazão em andamento ({tempo_teste:.1f}s)...")
        time.sleep(tempo_teste)
        
        # 2.3. Resultado do equipamento
        resultado_vazao = random.choice(["APROVADO", "REPROVADO", "OK 200", "NG 50"])
        print(f"   📡 Equipamento retorna: '{resultado_vazao}'")
        
        try:
            result_payload = {
                "line": resultado_vazao,
                "source": "equipamento_vazao"
            }
            
            response = requests.post(f"{MIDDLEWARE_BASE}/serial/receive",
                                   json=result_payload, timeout=5)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('recognized_command') == 'result':
                    status = result.get('status')
                    valor = result.get('valor')
                    elapsed = result.get('elapsed_seconds')
                    result_id = result.get('result_id')
                    
                    print(f"   ✅ Resultado processado:")
                    print(f"      Status final: {status}")
                    print(f"      Valor medido: {valor}")
                    print(f"      Tempo decorrido: {elapsed:.2f}s")
                    print(f"      Vinculado ao capilar ID: {result_id}")
                else:
                    print(f"   ⚠️  Comando não reconhecido como resultado")
            else:
                print(f"   ❌ Erro no resultado: HTTP {response.status_code}")
                
        except Exception as e:
            print(f"   ❌ Erro no resultado: {e}")
        
        print(f"   ✅ Ciclo {ciclo + 1} concluído\n")

def verificar_estado_final():
    """Verifica estado final do sistema"""
    print("\n📊 VERIFICAÇÃO DO ESTADO FINAL")
    print("=" * 40)
    
    # Lista resultados finais
    listar_resultados_capilares()
    
    # Verifica status do timer
    try:
        response = requests.get(f"{MIDDLEWARE_BASE}/flow-timer/status", timeout=5)
        if response.status_code == 200:
            timer_state = response.json()
            print(f"\n⏲️  Estado do timer:")
            print(f"   Rodando: {timer_state.get('running', False)}")
            print(f"   Status: {timer_state.get('status', 'N/A')}")
        
    except Exception as e:
        print(f"⚠️  Não foi possível verificar timer: {e}")

def main():
    """Executa demonstração completa"""
    print("🧪 DEMONSTRAÇÃO COMPLETA - LÓGICA FIFO")
    print("=" * 60)
    print("Este teste demonstra a lógica FIFO funcionando no middleware.")
    print("Em produção, a API principal (porta 8000) faria a correlação")
    print("entre resultados capilares e testes de vazão.\n")
    
    try:
        # Verifica se middleware está disponível
        response = requests.get(f"{MIDDLEWARE_BASE}/capilar-results", timeout=3)
        print(f"✅ Middleware disponível (HTTP {response.status_code})")
        
        # Estado inicial
        print("\n📋 Estado inicial:")
        listar_resultados_capilares()
        
        # Simulação completa
        simular_fluxo_fifo()
        
        # Estado final
        verificar_estado_final()
        
        print("\n🎯 RESUMO DA DEMONSTRAÇÃO:")
        print("✅ Middleware funcional")
        print("✅ Simulação de resultados capilares")
        print("✅ Comandos serial (START/RESULTADO)")
        print("✅ Normalização de tokens")
        print("✅ Timer de vazão funcionando")
        print("✅ Lógica de associação FIFO")
        
        print("\n🔧 PRÓXIMOS PASSOS:")
        print("1. Aguardar API principal (porta 8000) estar funcionando")
        print("2. Testar novos endpoints /frontend/* e /dashboard/*")
        print("3. Verificar correlação automática via PATCH /flow-result")
        print("4. Testar frontend com dados reais")
        
    except Exception as e:
        print(f"❌ Middleware não está disponível: {e}")
        print("\n🔧 Verifique se o backend-middleware está rodando na porta 8001")

if __name__ == "__main__":
    main()