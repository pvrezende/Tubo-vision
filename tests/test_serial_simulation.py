#!/usr/bin/env python3
"""
Script para simular comunicação serial e teste da lógica FIFO.

Simula:
1. Dispositivo enviando comando "start" 
2. Equipamento retornando resultado APROVADO/REPROVADO
3. Vinculação automática com itens na fila FIFO
"""

import requests
import json
import time
import random
from datetime import datetime

MIDDLEWARE_BASE = "http://localhost:8001/api"

def test_middleware_connection():
    """Testa se middleware está respondendo"""
    try:
        response = requests.get(f"{MIDDLEWARE_BASE}/serial/status", timeout=5)
        print(f"✅ Middleware Serial: HTTP {response.status_code}")
        return True
    except Exception as e:
        print(f"❌ Middleware não está respondendo: {e}")
        return False

def simulate_serial_commands():
    """Simula sequência completa de comandos seriais"""
    
    print("🔗 SIMULAÇÃO DE COMUNICAÇÃO SERIAL")
    print("=" * 40)
    
    # 1. Comando START (pedaleira/PLC)
    print("\n1️⃣ Simulando comando START (pedaleira)...")
    try:
        start_payload = {
            "line": "start",
            "source": "teste_serial"
        }
        
        response = requests.post(
            f"{MIDDLEWARE_BASE}/serial/receive",
            json=start_payload,
            timeout=5
        )
        
        if response.status_code == 200:
            result = response.json()
            print(f"   ✅ START processado: {result}")
            
            if result.get('recognized_command') == 'start':
                action = result.get('action', {})
                if action.get('started'):
                    print(f"   🚀 Timer iniciado para result_id: {action.get('result_id')}")
                else:
                    print(f"   ⚠️  Timer não iniciou: {action.get('reason')}")
        else:
            print(f"   ❌ Erro ao processar START: HTTP {response.status_code}")
            return False
            
    except Exception as e:
        print(f"   ❌ Erro na comunicação: {e}")
        return False
    
    # 2. Aguarda tempo do teste
    print("\n⏳ Aguardando teste de vazão (3 segundos)...")
    time.sleep(3)
    
    # 3. Resultado do equipamento
    print("\n2️⃣ Simulando resultado do equipamento de vazão...")
    
    # Simula diferentes tipos de resposta
    test_cases = [
        "APROVADO",
        "REPROVADO", 
        "OK 150",          # Formato com valor
        "NG 50",           # Formato alternativo
        "APROVADO_X1",     # Com sufixo (será normalizado)
    ]
    
    resultado = random.choice(test_cases)
    print(f"   📊 Simulando resposta do equipamento: '{resultado}'")
    
    try:
        result_payload = {
            "line": resultado,
            "source": "equipamento_vazao"
        }
        
        response = requests.post(
            f"{MIDDLEWARE_BASE}/serial/receive",
            json=result_payload,
            timeout=5
        )
        
        if response.status_code == 200:
            result = response.json()
            print(f"   ✅ Resultado processado: {result}")
            
            if result.get('recognized_command') == 'result':
                print(f"   📈 Status normalizado: {result.get('status')}")
                print(f"   🔢 Valor medido: {result.get('valor')}")
                print(f"   ⏱️  Tempo decorrido: {result.get('elapsed_seconds')}s")
                print(f"   🆔 Vinculado ao result_id: {result.get('result_id')}")
        else:
            print(f"   ❌ Erro ao processar resultado: HTTP {response.status_code}")
            
    except Exception as e:
        print(f"   ❌ Erro na comunicação: {e}")
        
    return True

def test_serial_normalization():
    """Testa normalização de tokens da serial"""
    print("\n🔧 TESTE DE NORMALIZAÇÃO DE TOKENS")
    print("=" * 40)
    
    test_tokens = [
        "APROVADO",
        "APROVADO_X",
        "APROVADO_123",
        "aprovado", 
        "REPROVADO",
        "reprovado_suffix",
        "OK",
        "ok_test",
        "NG", 
        "ng_variant",
        "INVALID_TOKEN"  # Este não deve ser reconhecido
    ]
    
    for token in test_tokens:
        print(f"\n🧪 Testando token: '{token}'")
        try:
            payload = {
                "line": token,
                "source": "teste_normalizacao"
            }
            
            response = requests.post(
                f"{MIDDLEWARE_BASE}/serial/receive",
                json=payload,
                timeout=5
            )
            
            if response.status_code == 200:
                result = response.json()
                if result.get('recognized_command') == 'result':
                    print(f"   ✅ Reconhecido como: {result.get('status')} (normalizado)")
                else:
                    print(f"   ℹ️  Não reconhecido como comando de resultado")
            else:
                print(f"   ❌ HTTP {response.status_code}")
                
        except Exception as e:
            print(f"   ❌ Erro: {e}")

def main():
    """Executa testes de simulação serial"""
    if not test_middleware_connection():
        print("\n❌ Middleware não está disponível. Verifique se está rodando na porta 8001.")
        return
    
    print("\n🚀 Iniciando testes de simulação serial...\n")
    
    # Teste 1: Simulação de fluxo completo
    if simulate_serial_commands():
        time.sleep(2)
        
        # Teste 2: Normalização de tokens
        test_serial_normalization()
    
    print("\n✨ Testes de simulação serial concluídos!")

if __name__ == "__main__":
    main()