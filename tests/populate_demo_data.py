#!/usr/bin/env python3
"""
Script rápido para popular dashboards com dados de demonstração.

Cria dados históricos para múltiplas instâncias para visualização imediata.
"""

import json
import random
import time
from datetime import datetime, timedelta

import requests

API_BASE = "http://localhost:8000/api"
DASHBOARD_URL = "http://localhost:8082"

# Frontend antigo desativado
# FRONTEND_OLD_URL = "http://localhost:5173"

# Dados de demonstração por instância
DEMO_DATA = {
    "fa2c3e8b": {
        "name": "Linha A - Produção Alta",
        "produtos": ["TUBO-2505-DEMO", "TUBO-2507-DEMO"],
        "count": 50,
        "aprovacao_visao": 0.93,
        "aprovacao_flow": 0.91,
    },
    "3d9a1f07": {
        "name": "Linha B - Produção Normal",
        "produtos": ["TUBO-2511-DEMO", "TUBO-2512-DEMO"],
        "count": 35,
        "aprovacao_visao": 0.89,
        "aprovacao_flow": 0.87,
    },
    "8b4e5c62": {
        "name": "Linha C - Turno Noite",
        "produtos": ["TUBO-2513-DEMO", "TUBO-2514-DEMO"],
        "count": 28,
        "aprovacao_visao": 0.85,
        "aprovacao_flow": 0.83,
    },
    "1e7d0a94": {
        "name": "Linha D - Desenvolvimento",
        "produtos": ["TUBO-DEV-001", "TUBO-DEV-002"],
        "count": 15,
        "aprovacao_visao": 0.72,
        "aprovacao_flow": 0.68,
    },
}


def criar_dados_historicos(instance_id: str, config: dict) -> tuple[int, int]:
    """Cria dados históricos para uma instância."""
    print(f"📊 Populando {config['name']} ({instance_id})...")

    base_time = datetime.now() - timedelta(hours=8)
    criados = 0
    processados = 0

    for i in range(config["count"]):
        timestamp = base_time + timedelta(minutes=i * 10 + random.randint(0, 5))

        aprovado_visao = random.random() < config["aprovacao_visao"]
        resultado_visao = "APROVADO" if aprovado_visao else "REPROVADO"

        item_id = f"{random.choice(config['produtos'])}-{i + 1:03d}"
        inspecao = {
            "item_id": item_id,
            "resultado": resultado_visao,
            "timestamp_inicio": (timestamp - timedelta(seconds=3)).isoformat(),
            "timestamp_fim": timestamp.isoformat(),
            "turno": "1" if timestamp.hour < 14 else "2",
            "operador": f"OP_{instance_id.upper().replace('-', '')}",
        }

        try:
            response = requests.post(
                f"{API_BASE}/inspections",
                params={"instance_id": instance_id},
                headers={"Content-Type": "application/json"},
                data=json.dumps(inspecao),
                timeout=5,
            )

            if response.status_code in (200, 201):
                criados += 1

                # Processa 100% dos itens para não quebrar o FIFO
                time.sleep(0.1)

                aprovado_flow = random.random() < config["aprovacao_flow"]
                flow_resultado = "APROVADO" if aprovado_flow else "REPROVADO"

                flow_response = requests.patch(
                    f"{API_BASE}/inspections/flow-result",
                    headers={"Content-Type": "application/json"},
                    data=json.dumps(
                        {
                            "resultado": flow_resultado,
                            "instance_id": instance_id,
                        }
                    ),
                    timeout=5,
                )

                if flow_response.status_code == 200:
                    capilar_resultado = resultado_visao
                    capilar_response = requests.patch(
                        f"{API_BASE}/inspections/capilar-result",
                        headers={"Content-Type": "application/json"},
                        data=json.dumps(
                            {
                                "resultado": capilar_resultado,
                                "instance_id": instance_id,
                                "turno": inspecao["turno"],
                            }
                        ),
                        timeout=5,
                    )

                    if capilar_response.status_code == 200:
                        processados += 1

        except Exception as e:
            print(f"   ❌ Erro ao criar {item_id}: {e}")

    print(f"   ✅ {criados} inspeções criadas, {processados} processadas")
    return criados, processados


def exibir_urls_dashboards() -> None:
    """Mostra as URLs atuais para acessar o sistema."""
    print("\n🎯 URLs para acessar o sistema:")
    print("=" * 60)

    for instance_id, config in DEMO_DATA.items():
        print(f"\n📊 {config['name']}:")
        print(f"   Dashboard principal: {DASHBOARD_URL}")
        print(f"   API: {API_BASE}/inspections?instance_id={instance_id}")
        print("   Frontend antigo: DESATIVADO (porta 5173)")

    print("\n🌐 Visão geral:")
    print(f"   Dashboard principal: {DASHBOARD_URL}")
    print(f"   API geral: {API_BASE}/inspections")
    print("   Frontend antigo: DESATIVADO (porta 5173)")


def verificar_api() -> bool:
    """Verifica se a API está funcionando."""
    try:
        response = requests.get("http://localhost:8000/health", timeout=5)
        if response.status_code == 200:
            print("✅ API funcionando")
            return True
    except Exception:
        pass

    print("[ERROR] API nao esta respondendo em localhost:8000")
    return False


def main() -> None:
    print("📦 Populador de Dados Demo - TuboVision")
    print("=" * 60)

    if not verificar_api():
        return

    print("\nEste script vai criar dados de demonstração para:")
    for _, config in DEMO_DATA.items():
        print(f"  • {config['name']} - {config['count']} inspeções")

    print(f"\nDashboard atual: {DASHBOARD_URL}")
    print("Frontend antigo (5173): DESATIVADO")

    confirma = input("\nProsseguir? (s/N): ").lower().strip()
    if confirma not in ["s", "sim", "y", "yes"]:
        print("Operação cancelada.")
        return

    print("\n🔄 Criando dados de demonstração...")

    total_criados = 0
    total_processados = 0

    for instance_id, config in DEMO_DATA.items():
        criados, processados = criar_dados_historicos(instance_id, config)
        total_criados += criados
        total_processados += processados

    print("\n✅ Concluído!")
    print(f"   Total: {total_criados} inspeções criadas")
    print(f"   Total: {total_processados} processadas via FIFO")

    exibir_urls_dashboards()


if __name__ == "__main__":
    main()