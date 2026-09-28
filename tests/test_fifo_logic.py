#!/usr/bin/env python3
"""
Script para simular dados de teste da lógica FIFO de dupla aprovação.

Este script:
1. Cria dados de inspeções simuladas
2. Testa os novos endpoints da API
3. Simula o fluxo serial 
4. Verifica se a lógica FIFO está funcionando corretamente
"""

import requests
import json
import time
import random
from datetime import datetime, timedelta

# URLs dos serviços
API_BASE = "http://localhost:8000/api"
MIDDLEWARE_BASE = "http://localhost:8001/api"

def test_api_connection():
    """Testa se as APIs estão respondendo"""
    try:
        response = requests.get(f"{API_BASE}/inspections", timeout=5)
        print(f"✅ API Principal: HTTP {response.status_code}")
        inspections = response.json()
        print(f"   Total inspeções: {len(inspections)}")
        
        response = requests.get(f"{MIDDLEWARE_BASE}/capilar-results", timeout=5)
        print(f"✅ Middleware: HTTP {response.status_code}")
        results = response.json()
        print(f"   Total resultados capilar: {len(results)}")
        
        return True
    except Exception as e:
        print(f"❌ Erro ao conectar APIs: {e}")
        return False

def create_test_inspections():
    """Cria dados de teste com diferentes estados de flow_result"""
    print("\n🔧 Criando dados de teste...")
    
    test_data = [
        # Aprovados em ambos (devem aparecer no dashboard)
        {
            "item_id": "TESTE_001", 
            "resultado": "APROVADO",
            "flow_result": "APROVADO",
            "turno": "1",
            "timestamp_fim": (datetime.now() - timedelta(minutes=30)).isoformat()
        },
        {
            "item_id": "TESTE_002",
            "resultado": "APROVADO", 
            "flow_result": "APROVADO",
            "turno": "1",
            "timestamp_fim": (datetime.now() - timedelta(minutes=25)).isoformat()
        },
        # Aprovado na visão, reprovado na vazão (NÃO deve aparecer no dashboard)
        {
            "item_id": "TESTE_003",
            "resultado": "APROVADO",
            "flow_result": "REPROVADO", 
            "turno": "1",
            "timestamp_fim": (datetime.now() - timedelta(minutes=20)).isoformat()
        },
        # Reprovado na visão (NÃO deve aparecer no dashboard)
        {
            "item_id": "TESTE_004",
            "resultado": "REPROVADO",
            "flow_result": "APROVADO",
            "turno": "1", 
            "timestamp_fim": (datetime.now() - timedelta(minutes=15)).isoformat()
        },
        # Aprovado na visão, aguardando vazão (NÃO deve aparecer no dashboard)
        {
            "item_id": "TESTE_005",
            "resultado": "APROVADO",
            "flow_result": None,
            "turno": "1",
            "timestamp_fim": (datetime.now() - timedelta(minutes=10)).isoformat()
        },
        {
            "item_id": "TESTE_006", 
            "resultado": "APROVADO",
            "flow_result": None,
            "turno": "1",
            "timestamp_fim": (datetime.now() - timedelta(minutes=5)).isoformat()
        }
    ]
    
    created = 0
    for data in test_data:
        try:
            # Simula criação via endpoint de inspeções
            payload = {
                "item_id": data["item_id"],
                "timestamp_fim": data["timestamp_fim"], 
                "turno": data["turno"],
                "resultado": data["resultado"],
                "confidence": 0.85,
                "motivos": [],
                "instance_id": "teste",
                "model_version": "v1.0.0",
                "evidence_path": f"evidencias/{data['item_id']}.jpg",
                "source_mode": "OFFLINE"
            }
            
            response = requests.post(f"{API_BASE}/inspections", json=payload, timeout=5)
            if response.status_code == 201:
                inspection = response.json()
                
                # Se tem flow_result, atualiza via PATCH
                if data["flow_result"]:
                    flow_payload = {
                        "resultado": data["flow_result"],
                        "turno": data["turno"]
                    }
                    patch_response = requests.patch(
                        f"{API_BASE}/inspections/flow-result", 
                        json=flow_payload,
                        timeout=5
                    )
                    if patch_response.status_code == 200:
                        print(f"   ✅ {data['item_id']}: {data['resultado']} + {data['flow_result']}")
                    else:
                        print(f"   ⚠️  {data['item_id']}: falha ao atualizar flow_result")
                else:
                    print(f"   ✅ {data['item_id']}: {data['resultado']} (aguardando vazão)")
                
                created += 1
            else:
                print(f"   ❌ {data['item_id']}: HTTP {response.status_code}")
                
        except Exception as e:
            print(f"   ❌ {data['item_id']}: {e}")
    
    print(f"📊 Criadas {created} inspeções de teste")
    return created > 0

def test_frontend_endpoints():
    """Testa os novos endpoints do frontend"""
    print("\n🔍 Testando novos endpoints...")
    
    today = datetime.now().strftime("%Y-%m-%d")
    
    try:
        # Teste endpoint de sumário do frontend
        response = requests.get(
            f"{API_BASE}/frontend/summary?date={today}&turno=1",
            timeout=10
        )
        
        if response.status_code == 200:
            print("✅ Frontend Summary endpoint funcionando")
            data = response.json()
            print(f"   📈 Visão: {data['visao_computacional']['aprovado']} aprovado, {data['visao_computacional']['reprovado']} reprovado")
            print(f"   🌊 Vazão: {data['teste_vazao']['aprovado']} aprovado, {data['teste_vazao']['reprovado']} reprovado, {data['teste_vazao']['pendente']} pendente")
            print(f"   ✨ Final: {data['resultado_final']['aprovado']} produtos completos")
        else:
            print(f"❌ Frontend Summary: HTTP {response.status_code}")
            print(f"   Resposta: {response.text}")
        
        # Teste endpoint de fila FIFO
        response = requests.get(f"{API_BASE}/frontend/queue-status", timeout=10)
        
        if response.status_code == 200:
            print("✅ FIFO Queue endpoint funcionando") 
            data = response.json()
            print(f"   🔄 Items na fila: {data['total_na_fila']}")
            for item in data['fila_fifo'][:3]:  # Mostra só os 3 primeiros
                print(f"      - {item['item_id']}: aguardando há {item['aguardando_vazao_ha_segundos']}s")
        else:
            print(f"❌ FIFO Queue: HTTP {response.status_code}")
        
    except Exception as e:
        print(f"❌ Erro ao testar endpoints: {e}")

def test_dashboard_endpoints():
    """Testa se dashboard mostra apenas dupla aprovação"""
    print("\n📊 Testando Dashboard (só dupla aprovação)...")
    
    today = datetime.now().strftime("%Y-%m-%d")
    
    try:
        response = requests.get(
            f"{API_BASE}/dashboard/summary?date={today}&turno=1",
            timeout=10
        )
        
        if response.status_code == 200:
            print("✅ Dashboard Summary funcionando")
            data = response.json()
            print(f"   👍 Aprovados finais: {data['aprovado']} (apenas dupla aprovação)")
            print(f"   👎 Reprovados/Pendentes: {data['reprovado']}")
            print(f"   📈 Eficiência global: {data['eficiencia']}%")
        else:
            print(f"❌ Dashboard: HTTP {response.status_code}")
            print(f"   Resposta: {response.text}")
            
    except Exception as e:
        print(f"❌ Erro ao testar dashboard: {e}")

def simulate_serial_flow():
    """Simula fluxo serial para associar itens na fila"""
    print("\n🔗 Simulando fluxo serial (FIFO)...")
    
    try:
        # Obter itens na fila
        response = requests.get(f"{API_BASE}/frontend/queue-status", timeout=5)
        if response.status_code != 200:
            print("❌ Não foi possível obter fila")
            return
            
        queue_data = response.json()
        queue_items = queue_data['fila_fifo']
        
        if not queue_items:
            print("   ℹ️  Nenhum item na fila para processar")
            return
            
        # Simula comando start (pedaleira)
        print("   🚀 Simulando comando 'start' via serial...")
        serial_payload = {
            "line": "start",
            "source": "simulacao"
        }
        
        response = requests.post(
            f"{MIDDLEWARE_BASE}/serial/receive",
            json=serial_payload,
            timeout=5
        )
        
        if response.status_code == 200:
            print("   ✅ Comando 'start' enviado com sucesso")
            start_result = response.json()
            print(f"      Timer iniciado: {start_result.get('action', {}).get('started', False)}")
        else:
            print(f"   ❌ Falha ao enviar 'start': HTTP {response.status_code}")
            
        # Aguarda um pouco (simula tempo do teste)
        print("   ⏳ Aguardando teste de vazão (5s)...")
        time.sleep(5)
        
        # Simula resultado do teste (aleatório para demonstração)
        resultado_simulado = random.choice(["APROVADO", "REPROVADO"])
        print(f"   📊 Simulando resultado de vazão: {resultado_simulado}")
        
        serial_payload = {
            "line": f"{resultado_simulado} 100",  # resultado + valor
            "source": "simulacao"
        }
        
        response = requests.post(
            f"{MIDDLEWARE_BASE}/serial/receive",
            json=serial_payload,
            timeout=5
        )
        
        if response.status_code == 200:
            print(f"   ✅ Resultado '{resultado_simulado}' processado via serial")
            result = response.json()
            print(f"      Status: {result.get('status')}, Valor: {result.get('valor')}")
        else:
            print(f"   ❌ Falha ao processar resultado: HTTP {response.status_code}")
            
    except Exception as e:
        print(f"❌ Erro na simulação serial: {e}")

def main():
    """Executa todos os testes"""
    print("🧪 TESTE DA LÓGICA FIFO - DUPLA APROVAÇÃO")
    print("=" * 50)
    
    # 1. Teste de conectividade
    if not test_api_connection():
        print("\n❌ APIs não estão respondendo. Verifique se os serviços estão rodando.")
        return
    
    # 2. Criação de dados de teste
    if create_test_inspections():
        time.sleep(2)  # Aguarda processamento
        
        # 3. Teste dos novos endpoints
        test_frontend_endpoints()
        test_dashboard_endpoints()
        
        # 4. Simulação do fluxo serial
        simulate_serial_flow()
        
        # 5. Verificação final
        print("\n🔄 Verificação final após simulação...")
        time.sleep(3)
        test_frontend_endpoints()
        test_dashboard_endpoints()
    
    print("\n✨ Testes concluídos!")

if __name__ == "__main__":
    main()