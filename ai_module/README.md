# TuboVision - ai_module (refeito do zero)

Este módulo foi refeito com foco em organização, simplicidade e manutenção.

## O que ele faz

- Escolhe a câmera a ser usada
- Permite cadastrar um **modelo de capilar** (ex.: `2514`) a partir da câmera
- Salva 1 ou mais imagens de referência por modelo
- Usa **feature-based alignment** (ORB + Homography) para alinhar a imagem atual com a referência
- Aplica **binarização** para comparação visual
- Aprova quando o modelo atual bate com o modelo selecionado
- Reprova quando entra um modelo diferente
- Pode enviar o resultado para sua API atual

## Estrutura

```text
ai_module/
├── configs/
│   └── default.yaml
├── evidences/
├── models/
│   └── <modelo>/
│       ├── metadata.json
│       └── refs/
├── samples/
├── ui/
│   └── app.py
├── vision/
│   ├── alignment.py
│   ├── api_client.py
│   ├── binarization.py
│   ├── camera.py
│   ├── config.py
│   ├── inspection.py
│   ├── model_registry.py
│   ├── roi.py
│   └── storage.py
├── requirements.txt
├── run_app.py
└── run_headless.py
```

## Instalação

### 1) Criar ambiente virtual

```bash
python -m venv .venv
```

### 2) Ativar ambiente

Windows (PowerShell):

```bash
.\.venv\Scripts\Activate.ps1
```

Windows (CMD):

```bash
.\.venv\Scripts\activate
```

### 3) Instalar dependências

```bash
pip install -r requirements.txt
```

## Como usar

### Abrir a interface

```bash
python run_app.py
```

### Fluxo recomendado

1. Clique em **Escanear câmeras**
2. Escolha a câmera
3. Ajuste a ROI se precisar no `configs/default.yaml`
4. Digite o nome do modelo, por exemplo: `2514`
5. Posicione o capilar correto na câmera
6. Clique em **Salvar referência** uma ou mais vezes
7. Selecione o modelo `2514`
8. Clique em **Inspecionar frame** ou ative **Inspeção contínua**
9. Se entrar `2514`, tende a aprovar
10. Se entrar `2512`, tende a reprovar

## Como funciona a decisão

1. Recorta a ROI
2. Faz alinhamento por features (ORB)
3. Gera imagem binária da referência e da peça atual
4. Compara:
   - taxa de matches ORB
   - inliers da homografia
   - IoU entre máscaras binárias
   - diferença de área
   - diferença de Hu Moments
5. Aprova apenas se os limiares mínimos forem atingidos

## Arquivos de modelo

Cada modelo fica em:

```text
models/2514/
  metadata.json
  refs/
    ref_001.png
    ref_002.png
```

Quanto mais referências boas do mesmo modelo, melhor.

## Integração com sua API

Se quiser enviar resultados para sua API existente, configure no `configs/default.yaml`:

```yaml
api:
  enabled: true
  base_url: http://localhost:8000/api/inspections
```

## Observações práticas

- Feature-based alignment funciona melhor quando o capilar está em posição semelhante e com boa iluminação.
- A ROI deve focar só a região onde o capilar aparece.
- Salve referências limpas do modelo correto.
- Para separar `2514` de `2512`, o ideal é salvar pelo menos 5 referências do `2514`.

