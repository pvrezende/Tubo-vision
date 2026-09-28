#!/usr/bin/env python3
"""
Simulador de inspecoes multi-instancia para o dashboard consolidado.

Regras:
- Carrega instancias reais de ai_module/configs/instances.yaml
- Envia dados para /api/inspections usando instance_id real (id da instancia)
- Exibe somente URLs do dashboard consolidado (nao por instancia)
"""

from __future__ import annotations

import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

import requests

try:
    import yaml
except Exception:
    yaml = None

API_BASE = "http://localhost:8000/api"
DASHBOARD_URL = "http://localhost:8082"
WS_GLOBAL_URL = "ws://localhost:8000/ws/global"

# Frontend antigo desativado
# FRONTEND_URL = "http://localhost:5173"


@dataclass
class InstanceProfile:
    id: str
    name: str
    active: bool
    aprovacao_rate: float
    volume_por_hora: int
    produtos: List[str]


def load_instances_from_yaml() -> List[dict]:
    root = Path(__file__).resolve().parents[1]
    path = root / "ai_module" / "configs" / "instances.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Arquivo de instancias nao encontrado: {path}")

    text = path.read_text(encoding="utf-8")
    if yaml is not None:
        raw = yaml.safe_load(text) or {}
        items = raw.get("instances") or []
        return [i for i in items if isinstance(i, dict) and i.get("id")]

    instances: List[dict] = []
    current: dict | None = None

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if stripped == "instances:":
            continue

        if stripped.startswith("- "):
            if current and current.get("id"):
                instances.append(current)
            current = {}
            payload = stripped[2:].strip()
            if payload and ":" in payload:
                k, v = payload.split(":", 1)
                current[k.strip()] = _parse_scalar(v.strip())
            continue

        if current is not None and ":" in stripped:
            k, v = stripped.split(":", 1)
            current[k.strip()] = _parse_scalar(v.strip())

    if current and current.get("id"):
        instances.append(current)

    return instances


def _parse_scalar(value: str):
    if value == "":
        return ""
    if value.startswith("'") and value.endswith("'") and len(value) >= 2:
        return value[1:-1]
    if value.startswith('"') and value.endswith('"') and len(value) >= 2:
        return value[1:-1]
    low = value.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return value


def build_profiles(instances: List[dict]) -> Dict[str, InstanceProfile]:
    profiles: Dict[str, InstanceProfile] = {}
    for idx, item in enumerate(instances):
        iid = str(item.get("id"))
        name = str(item.get("name") or iid)
        active = bool(item.get("active"))

        volume = 100 if active else 30
        aprovacao = 0.9 if active else 0.75
        produtos = [
            f"TUBO-{idx + 1:02d}A",
            f"TUBO-{idx + 1:02d}B",
            f"TUBO-{idx + 1:02d}C",
        ]

        profiles[iid] = InstanceProfile(
            id=iid,
            name=name,
            active=active,
            aprovacao_rate=aprovacao,
            volume_por_hora=volume,
            produtos=produtos,
        )
    return profiles


def verificar_api() -> bool:
    try:
        resp = requests.get("http://localhost:8000/health", timeout=5)
        if resp.status_code == 200:
            print("[OK] API principal funcionando")
            return True
    except Exception:
        pass

    print("[ERROR] API principal nao esta respondendo em localhost:8000")
    return False


def exibir_urls_consolidadas(instance_ids: List[str] | None = None) -> None:
    print("\nURLs do Sistema Consolidado:")
    print("=" * 60)
    print(f"Dashboard principal: {DASHBOARD_URL}")
    print(f"API inspecoes:       {API_BASE}/inspections")
    print(f"WebSocket global:    {WS_GLOBAL_URL}")
    print("Frontend antigo:     DESATIVADO (porta 5173)")
    if instance_ids:
        print("Instancias carregadas:")
        for iid in instance_ids:
            print(f"  - {iid}")


def gerar_item_id(profile: InstanceProfile, counter: int) -> str:
    produto = random.choice(profile.produtos)
    ts = int(time.time())
    return f"{produto}-{ts}-{counter:03d}"


def gerar_inspecao(profile: InstanceProfile, counter: int) -> dict:
    aprovado = random.random() < profile.aprovacao_rate
    resultado = "APROVADO" if aprovado else "REPROVADO"

    agora = datetime.now()
    inicio = agora - timedelta(seconds=random.randint(3, 8))
    fim = inicio + timedelta(seconds=random.randint(2, 5))

    return {
        "item_id": gerar_item_id(profile, counter),
        "resultado": resultado,
        "timestamp_inicio": inicio.isoformat(),
        "timestamp_fim": fim.isoformat(),
        "turno": "1",
        "operador": f"OP_{profile.id[:8].upper()}_{random.randint(1, 5)}",
    }


def criar_inspecao(instance_id: str, payload: dict) -> bool:
    try:
        resp = requests.post(
            f"{API_BASE}/inspections",
            params={"instance_id": instance_id},
            headers={"Content-Type": "application/json"},
            data=json.dumps(payload),
            timeout=10,
        )
        if resp.status_code in (200, 201):
            print(f"[OK] [{instance_id[:8]}] {payload['item_id']} - {payload['resultado']}")
            return True
        print(f"[ERROR] [{instance_id[:8]}] HTTP {resp.status_code}: {resp.text}")
        return False
    except Exception as exc:
        print(f"[ERROR] [{instance_id[:8]}] Falha ao criar inspecao: {exc}")
        return False


def simular_flow_fifo(instance_id: str) -> bool:
    try:
        flow_resultado = "APROVADO" if random.random() < 0.9 else "REPROVADO"
        resp = requests.patch(
            f"{API_BASE}/inspections/flow-result",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"resultado": flow_resultado, "instance_id": instance_id}),
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            print(f"[FIFO] [{instance_id[:8]}] {data.get('item_id', 'N/A')} -> {flow_resultado}")
            return True
        return False
    except Exception as exc:
        print(f"[ERROR] [{instance_id[:8]}] Erro FIFO: {exc}")
        return False


def simular_instancia(profile: InstanceProfile, duracao_minutos: int) -> None:
    print(f"\nIniciando simulacao: {profile.name} ({profile.id})")
    print(f"  Volume: {profile.volume_por_hora}/hora")
    print(f"  Taxa de aprovacao: {int(profile.aprovacao_rate * 100)}%")
    print(f"  Status configurado: {'ATIVA' if profile.active else 'INATIVA'}")

    inicio = time.time()
    fim = inicio + (duracao_minutos * 60)
    intervalo = 3600 / profile.volume_por_hora
    counter = 1

    while time.time() < fim:
        payload = gerar_inspecao(profile, counter)
        ok = criar_inspecao(profile.id, payload)
        if ok:
            counter += 1
            if counter % random.randint(3, 5) == 0:
                time.sleep(1)
                simular_flow_fifo(profile.id)

        sleep_time = max(0.5, intervalo + random.uniform(-0.3, 0.3))
        time.sleep(sleep_time)

    print(f"\n[OK] [{profile.id[:8]}] Simulacao concluida - {counter - 1} inspecoes criadas")


def escolher_instancias(ids: List[str], profiles: Dict[str, InstanceProfile]) -> List[str]:
    print("\nInstancias configuradas:")
    for i, iid in enumerate(ids, start=1):
        p = profiles[iid]
        status = "ATIVA" if p.active else "INATIVA"
        print(f"  {i}. {p.name} ({iid}) - {status}")

    escolha = input("\nSimular quais instancias? (1,2,3... ou 'todas' ou Enter=ativas): ").strip()

    if escolha == "":
        ativas = [iid for iid in ids if profiles[iid].active]
        return ativas if ativas else ids

    if escolha.lower() in ("todas", "all"):
        return ids

    try:
        idxs = [int(x.strip()) - 1 for x in escolha.split(",") if x.strip()]
        selecionadas = [ids[i] for i in idxs if 0 <= i < len(ids)]
        return selecionadas if selecionadas else []
    except Exception:
        return []


def main() -> None:
    print("Simulador Multi-Instancia - TuboVision")
    print("=" * 60)

    if not verificar_api():
        return

    try:
        instances = load_instances_from_yaml()
    except Exception as exc:
        print(f"[ERROR] Nao foi possivel carregar instances.yaml: {exc}")
        return

    if not instances:
        print("[ERROR] Nenhuma instancia encontrada no instances.yaml")
        return

    profiles = build_profiles(instances)
    ids = list(profiles.keys())

    try:
        duracao = int(input("Duracao da simulacao em minutos (padrao 5): ").strip() or "5")
    except ValueError:
        duracao = 5

    print(f"\nIniciando simulacao por {duracao} minuto(s)...")
    print("Ctrl+C para parar a qualquer momento")

    exibir_urls_consolidadas(ids)

    selecionadas = escolher_instancias(ids, profiles)
    if not selecionadas:
        print("[ERROR] Nenhuma instancia valida selecionada")
        return

    print(f"\nSimulando {len(selecionadas)} instancia(s) em paralelo...")

    try:
        with ThreadPoolExecutor(max_workers=len(selecionadas)) as pool:
            futures = [pool.submit(simular_instancia, profiles[iid], duracao) for iid in selecionadas]
            for fut in futures:
                fut.result()
    except KeyboardInterrupt:
        print("\nSimulacao interrompida pelo usuario")

    exibir_urls_consolidadas(ids)
    print("\n[OK] Simulacao concluida! Verifique o dashboard principal acima.")


if __name__ == "__main__":
    main()