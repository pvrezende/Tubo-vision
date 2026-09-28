#!/usr/bin/env python3
"""
Script para testar uma instância específica rapidamente.

Uso:
    python test_single_instance.py linha-a
    python test_single_instance.py linha-b
"""

import sys
import requests
import json
from datetime import datetime, timedelta

API_BASE = "http://localhost:8000/api"
DASHBOARD_URL = "http://localhost:8082"


def criar_teste_instancia(instance_id, quantidade=10):
    """Cria dados de teste para uma instância específica"""
    print(f"🧪 Testando instância: {instance_id}")

    # Dados variados por instância
    produtos_map = {
        "linha-a": ["TUBO-2505", "TUBO-2507"],
        "linha-b": ["TUBO-2511", "TUBO-2512"],
        "linha-c": ["TUBO-2513", "TUBO-2514"],
        "default": ["TUBO-TEST-001"]
    }

    produtos = produtos_map.get(instance_id, produtos_map["default"])

    criados = 0
    for i in range(quantidade):
        timestamp = datetime.now() - timedelta(minutes=i * 2)

        inspecao = {
            "item_id": f"{produtos[i % len(produtos)]}-TEST-{i+1:03d}",
            "resultado": "APROVADO" if i % 3 != 0 else "REPROVADO",
            "timestamp_inicio": (timestamp - timedelta(seconds=3)).isoformat(),
            "timestamp_fim": timestamp.isoformat(),
            "turno": "1",
            "operador": f"TEST_{instance_id.upper()}"
        }

        try:
            response = requests.post(
                f"{API_BASE}/inspections",
                params={"instance_id": instance_id},
                headers={"Content-Type": "application/json"},
                data=json.dumps(inspecao),
                timeout=5
            )

            if response.status_code in [200, 201]:
                print(f"  ✅ {inspecao['item_id']} - {inspecao['resultado']}")
                criados += 1
            else:
                print(f"  ❌ Erro HTTP {response.status_code}: {response.text}")

        except Exception as e:
            print(f"  ❌ Erro: {e}")

    print(f"\n📊 Resultado: {criados}/{quantidade} inspeções criadas")
    print(f"🌐 Dashboard geral: {DASHBOARD_URL}")
    print(f"🔍 API filtrada: {API_BASE}/inspections?instance_id={instance_id}")


def verificar_api():
    try:
        resp = requests.get("http://localhost:8000/health", timeout=5)
        return resp.status_code == 200
    except Exception:
        return False


def main():
    if len(sys.argv) < 2:
        print("❌ Uso: python test_single_instance.py <instance_id> [quantidade]")
        print("Exemplos:")
        print("  python test_single_instance.py linha-a")
        print("  python test_single_instance.py linha-b 20")
        print("  python test_single_instance.py minha-linha-teste")
        return

    instance_id = sys.argv[1]
    quantidade = int(sys.argv[2]) if len(sys.argv) > 2 else 10

    if not verificar_api():
        print("❌ API não está respondendo em http://localhost:8000")
        return

    criar_teste_instancia(instance_id, quantidade)


if __name__ == "__main__":
    main()