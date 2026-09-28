# Sistema de Testes - TuboVision Capilar

Este diretório contém todos os testes automatizados e simulações do sistema TuboVision Capilar, incluindo testes de integração, simulações de hardware e validação end-to-end.

## Estrutura dos Testes

```
tests/
├── README.md                    
├── pytest.ini                    # Configurações do pytest
├── requirements-integration.txt   # Dependências específicas dos testes
├── run_integration_tests.py      # Runner principal dos testes de integração
├── generate_friendly_report.py   # Gerador de relatórios de teste HTML
├── integration/                  # Testes de integração end-to-end
│   ├── conftest.py              # Fixtures e configurações pytest
│   └── test_system_integration.py # Testes de integração principal
└── reports/                     # Relatórios gerados automaticamente
    └── test_report-*.html   # Relatório de teste HTML (único gerado)
```

*Arquivos XML temporários são removidos automaticamente após a geração do relatório.*

## Tipos de Testes

### 1. Testes de Integração (`integration/`)

Validam a comunicação e funcionamento entre todos os componentes do sistema:

#### Testes Incluídos:
- **Inicialização dos Serviços**: Verifica se API, middleware e dashboard estão funcionando

`` pytest tests/integration/test_system_integration.py::test_application_initialization -v ``

- **Frontend React**: Valida se a aplicação web está servindo corretamente

`` pytest tests/integration/test_system_integration.py::test_frontend_app_smoke -v ``

- **Criação e Listagem por Instância**: Testa CRUD de inspeções com filtro por instância

`` pytest tests/integration/test_system_integration.py::test_create_and_list_by_instance -v ``

- **Comunicação API-Middleware**: Verifica a ponte entre camadas

`` pytest tests/integration/test_system_integration.py::test_api_to_middleware_communication -v ``

- **WebSocket em Tempo Real**: Valida atualizações em tempo real via WebSocket

`` pytest tests/integration/test_system_integration.py::test_websocket_push_on_new_result -v ``

- **Fluxo FIFO Completo**: Testa a lógica FIFO e regras de aprovação

`` pytest tests/integration/test_system_integration.py::test_full_flow_fifo_and_dashboard_summary -v ``

- **Frontend com Múltiplas Visões**: Verifica métricas separadas e fila de pendências

`` pytest tests/integration/test_system_integration.py::test_frontend_separate_metrics_and_queue -v ``

- **Simulação Porta COM**: Testa sem hardware físico real

`` pytest tests/integration/test_system_integration.py::test_portcom_simulation_without_hardware -v ``

- **Validação AI Module**: Simula câmera através de arquivo de vídeo

`` pytest tests/integration/test_system_integration.py::test_ai_module_camera_simulation_from_video_file -v ``

### 2. Testes de Simulação (Raiz do projeto)

#### Scripts de Simulação Disponíveis:
- `test_fifo_logic.py`: Simula lógica FIFO de dupla aprovação
- `test_serial_simulation.py`: Simula comunicação serial e comandos  
- `quick_test.py`: Testes rápidos de funcionalidades básicas
- `test_cam.py`: Testes de câmera e captura
- `simulate_multi_instance.py`: **NOVO** - Simulação em tempo real de múltiplas linhas de produção
- `populate_demo_data.py`: **NOVO** - Popular dados de demonstração para múltiplas instâncias

#### Simulação Multi-Instância

**Simulação em Tempo Real** (produção contínua):
```bash
# Simula múltiplas linhas de produção simultaneamente
python simulate_multi_instance.py
```

**Popular Dados de Demo** (dados históricos instantâneos):
```bash
# Cria dados históricos para visualização imediata dos dashboards
python populate_demo_data.py
```

**Instâncias Simuladas:**
- `linha-a`: Linha Produção A (alta performance, 92% aprovação)
- `linha-b`: Linha Produção B (performance normal, 88% aprovação)
- `linha-c-noite`: Linha Turno Noturno (85% aprovação)
- `linha-d-dev`: Linha Desenvolvimento (70% aprovação)

**URLs por Instância:**
- Frontend: `http://localhost:5173?instance=linha-a`
- Dashboard (único): `http://localhost:8082`
- API: `http://localhost:8000/api/inspections?instance_id=linha-a`

## Como Executar os Testes

### Relatórios de Teste Detalhados

O sistema gera relatórios HTML **interativos e detalhados** que mostram o fluxo passo-a-passo de cada teste.

#### 1. Geração de Relatório

Execute os testes para gerar relatório automático:

```bash
python tests/run_integration_tests.py
```

**Arquivos gerados:**
- `tests/reports/test_report-{timestamp}.html` - Relatório com timestamp
- `tests/reports/test_report.html` - Link permanente para o último relatório

#### 2. Funcionalidades do Relatório

**Visualização Detalhada:**
- 🔍 **Clique** nas linhas da tabela para ver fluxo passo-a-passo
- 📡 **Requisições HTTP** com payloads e respostas
- ✅ **Evidências** comprovadas de cada validação  
- 📋 **Logs** de execução capturados
- 🎯 **Resultado final** com detalhes de falha/sucesso

**Botões Interativos:**
- 🏭 **Teste Completo Multi-Instância** - Executa todo o fluxo
- 📊 **Popular Dados Demo** - Cria dados de 4 instâncias
- 🔍 **Validar Sistema** - Verifica status em tempo real
- 🧹 **Limpar Dados** - Remove dados de teste

#### 3. API Interativa (Opcional)

Para botões funcionais no relatório HTML:

```bash
# Terminal 1: Iniciar API para relatório
python report_api_server.py

# Terminal 2: Executar testes
python tests/run_integration_tests.py

# No navegador: Abrir tests/reports/test_report.html
```

**Endpoints da API:**
- `GET /health` - Status da API
- `POST /run-populate-demo` - Popula dados  
- `POST /run-validation` - Executa validação
- `GET /simulate-multi` - Inicia simulação

#### 4. Exemplo de Fluxo Detalhado

Para o teste `test_create_and_list_by_instance`, o relatório mostra:

```
🔄 Fluxo Executado:
📝 POST http://localhost:8000/api/inspections com dados de teste
🏷️ Enviando instance_id: 'linha-test-123'  
📊 Payload: {approved: true, timestamp: '...', product_type: 'Test'}
✅ Status 201 - Inspeção criada com sucesso
🔍 GET http://localhost:8000/api/inspections?instance_id=linha-test-123
📋 Verificando filtro por instância funciona
✅ Retorna apenas dados da instância especificada

✅ Evidências Comprovadas:
✅ Record criado no banco com ID  
✅ Filtro por instance_id funciona
✅ JSON response válido

📋 Logs de Execução:
STDOUT: 
2026-03-06 15:30:15 [INFO] Teste iniciado...
2026-03-06 15:30:16 [INFO] POST /api/inspections - 201
2026-03-06 15:30:17 [INFO] GET filtrado retornou 1 resultado
```

#### 5. Abrindo Relatórios

**No navegador:**
```bash
# Abrir diretamente
start tests/reports/test_report.html

# Ou via python
python -m webbrowser tests/reports/test_report.html
```

**No VS Code:**
```bash
code tests/reports/test_report.html
```

### Testes de Integração Completos

```bash
# Executar todos os testes de integração (gera apenas relatório de teste HTML)
python tests/run_integration_tests.py

# Ou usando pytest diretamente (sem relatório)
pytest tests/integration -m integration -v
```

### Testes Individuais de Simulação

```bash
# Teste da lógica FIFO
python test_fifo_logic.py

# Simulação serial
python test_serial_simulation.py

# Teste rápido
python quick_test.py
```

### Configuração do Ambiente

```bash
# Instalar dependências dos testes
pip install -r tests/requirements-integration.txt

# Configurar variáveis de ambiente (opcional)
export TV_API_BASE=http://localhost:8000
export TV_MIDDLEWARE_BASE=http://localhost:8001
export TV_DASHBOARD_BASE=http://localhost:8082
export TV_FRONTEND_BASE=http://localhost:5173
```

## Configurações Avançadas

### Variáveis de Ambiente Disponíveis

| Variável | Padrão | Descrição |
|----------|--------|-----------|
| `TV_API_BASE` | `http://localhost:8000` | URL base da API principal |
| `TV_MIDDLEWARE_BASE` | `http://localhost:8001` | URL base do middleware |
| `TV_DASHBOARD_BASE` | `http://localhost:8082` | URL base do dashboard |
| `TV_FRONTEND_BASE` | `http://localhost:5173` | URL base do frontend React |
| `TV_CHECK_DASHBOARD` | `1` | Se deve verificar dashboard (1=sim, 0=não) |
| `TV_REQUIRE_FRONTEND` | `0` | Se frontend é obrigatório (1=sim, 0=não) |

### Markers do Pytest

```bash
# Executar apenas testes marcados como integração
pytest -m integration

# Executar com relatório HTML
pytest --html=report.html --self-contained-html
```

## Relatórios

### Tipos de Relatórios Gerados

**Relatório de Teste HTML** (`test_report-*.html`):
- Visão dos resultados dos testes
- Resumo visual com status PASSOU/FALHOU
- Métricas de tempo e taxa de sucesso

*Nota: O sistema foi configurado para gerar apenas o relatório de teste HTML. Outros formatos podem ser gerados manualmente usando pytest diretamente.*

### Gerando Outros Tipos de Relatórios (Opcional)

Se precisar dos relatórios técnicos detalhados:

1. **Relatório Técnico Completo**:
   ```bash
   pytest tests/integration -m integration --html=tests/reports/technical.html --self-contained-html -v
   ```

2. **Relatório JUnit XML**:
   ```bash
   pytest tests/integration -m integration --junitxml=tests/reports/junit.xml -v
   ```

### Descrição dos Testes no Relatório

Os relatórios incluem descrições amigáveis para cada teste:

- **Inicialização dos serviços**: Verifica se API, middleware e dashboard estão funcionando
- **Frontend React no ar**: Valida se a aplicação web está entregando a interface
- **Criação e listagem por instância**: Testa CRUD básico com isolamento por instância
- **Comunicação entre camadas**: Verifica se a API encaminha dados para o middleware
- **WebSocket em tempo real**: Testa atualizações automáticas na interface
- **Fluxo FIFO completo**: Valida regras de negócio de aprovação dupla
- **Frontend com visões separadas**: Testa métricas independentes e fila de pendências
- **Simulação porta COM**: Testa funcionalidade sem hardware físico
- **AI Module com câmera simulada**: Valida processamento de vídeo simulado

## Debugging e Troubleshooting

### Problemas Comuns

1. **Serviços não estão executando**:
   ```bash
   # Verificar se todos os serviços estão no ar
   docker-compose up -d
   # Ou manualmente verificar cada endpoint
   curl http://localhost:8000/api/health
   curl http://localhost:8001/health
   ```

2. **Testes de WebSocket falhando**:
   - Verificar se o middleware está processando mensagens
   - Verificar logs do WebSocket no browser (se testando frontend)

3. **Timeouts nos testes**:
   - Aumentar valores de timeout nos fixtures
   - Verificar performance do sistema durante os testes

### Logs e Debug

```bash
# Executar com logs verbosos
pytest tests/integration -v -s

# Executar um teste específico
pytest tests/integration/test_system_integration.py::test_application_initialization -v
```

## Arquitetura de Testes

### Fixtures Principais (`conftest.py`)

- `api_base`: URL base da API principal
- `middleware_base`: URL base do middleware  
- `dashboard_base`: URL base do dashboard
- `frontend_base`: URL base do frontend React
- `http_session`: Sessão HTTP reutilizável
- `unique_instance_id`: ID único para isolamento de testes
- `ws_url`: URL do WebSocket para testes em tempo real

### Estratégia de Isolamento

Cada teste utiliza IDs únicos para evitar interferência entre execuções paralelas ou sequenciais.

### Validação End-to-End

Os testes seguem o fluxo real do usuário:
1. Frontend → API → Middleware → Database
2. WebSocket notifications em tempo real  
3. Validação de estado em cada camada

## Adicionando Novos Testes

### Template para Novo Teste de Integração

```python
@pytest.mark.integration
def test_nova_funcionalidade(http_session, api_base, unique_instance_id):
    """Descrição do que este teste valida."""
    # Arrange - preparar dados
    payload = {"test": "data", "instance_id": unique_instance_id}
    
    # Act - executar ação
    response = http_session.post(f"{api_base}/api/novo-endpoint", json=payload)
    
    # Assert - verificar resultado
    assert response.status_code == 201
    assert response.json()["status"] == "success"
```

### Adicionando Nova Simulação

1. Criar arquivo `test_nova_simulacao.py` na raiz
2. Incluir docstring explicativa
3. Usar padrão de URLs configuráveis
4. Adicionar validações apropriadas

## Checklist de Validação

Antes de fazer deploy ou release, verificar se todos os testes passam:

- [ ] Inicialização de todos os serviços
- [ ] Frontend carregando corretamente  
- [ ] CRUD básico de inspeções
- [ ] Comunicação API ↔ Middleware
- [ ] WebSocket funcionando em tempo real
- [ ] Lógica FIFO e regras de negócio
- [ ] Interface com múltiplas visões
- [ ] Simulação de hardware (porta COM)
- [ ] AI Module com fonte de vídeo simulada

## Contribuindo

Para adicionar novos testes:

1. Seguir padrão de nomenclatura `test_*.py`
2. Usar fixtures existentes quando possível
3. Adicionar descrição no dicionário `TEST_DESCRIPTIONS`
4. Documentar casos de uso específicos
5. Incluir validações de erro além de casos felizes

## Links Relevantes

- [Pytest Documentation](https://docs.pytest.org/)
- [pytest-html Plugin](https://pytest-html.readthedocs.io/)
- [requests Library](https://docs.python-requests.org/)
- [websocket-client](https://pypi.org/project/websocket-client/)

---

**Última atualização**: Março 2026  
## Scripts de Utilitário

Ferramentas auxiliares para gerenciamento e diagnóstico do sistema:

### 1. Limpeza de Dados (`cleanup_instance_data.py`)

Remove dados de teste de instâncias específicas quando necessário:

```bash
python cleanup_instance_data.py
```

**Funcionalidades:**
- Lista todas as instâncias com dados
- Permite limpeza seletiva ou completa  
- Contagem de inspeções por instância
- Confirmação obrigatória antes da remoção

**Opções de uso:**
```bash
# Executar e seguir menu interativo
python cleanup_instance_data.py

# Opções disponíveis no menu:
# - Nome específico da instância (ex: "linha-a")
# - "todas" para limpar todas as instâncias  
# - "demo" para limpar apenas dados de demonstração
```

### 2. Validação do Sistema (`validate_system.py`)

Verifica integridade e funcionamento do sistema multi-instância:

```bash
python validate_system.py
```

**Verificações realizadas:**
- Conectividade da API (localhost:8000/api/health)
- Disponibilidade do frontend (localhost:3000)
- Disponibilidade do dashboard (localhost:5000)
- Análise de dados por instância
- Taxa de aprovação por linha de produção
- Estatísticas gerais do sistema

**Exemplo de saída:**
```
🔍 VALIDAÇÃO SISTEMA MULTI-INSTÂNCIA
====================================
✅ API respondendo corretamente
✅ Frontend acessível em localhost:3000
✅ Dashboard acessível em localhost:5000

📊 Analisando dados por instância...

📋 Instância: linha-a
   • Total de inspeções: 45
   • Taxa de aprovação: 87.5% (40 OK, 5 NG)
   • Hoje: 15, Ontem: 20, Outras: 10
```

### 3. Scripts de Monitoramento

Use os scripts de validação em conjunto com os de simulação:

**Fluxo recomendado:**
```bash
# 1. Popular dados iniciais
python populate_demo_data.py

# 2. Validar sistema
python validate_system.py

# 3. Executar simulação em tempo real
python simulate_multi_instance.py

# 4. Monitorar durante execução (em outro terminal)
python validate_system.py

# 5. Limpar dados quando necessário
python cleanup_instance_data.py
```

---

**Contato**: Equipe TuboVision Development