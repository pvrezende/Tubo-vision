# Model Manager - TuboVision

Este documento explica como usar o sistema de cadastro e treinamento de modelos adicionado ao TuboVision.

## 📋 Visão Geral

O Model Manager permite:
- Capturar imagens de diferentes modelos de tubos
- Treinar assinaturas específicas para cada modelo
- Definir qual modelo está ativo para inspeção
- Integração automática com a câmera selecionada no sistema

## 🚀 Como Usar

### 1. Acessando o Model Manager

Na interface principal do TuboVision, clique no botão **🧠** (ícone de cérebro) ao lado do botão de configurações ⚙️.

### 2. Cadastrando um Novo Modelo

1. **Digite o nome do modelo** (ex: "2508", "3210", etc.)
2. Clique em **"Iniciar Câmera"**
3. Posicione o tubo na frente da câmera
4. Clique em **"Capturar (salvar)"** para salvar cada amostra
5. **Recomendado:** Capture pelo menos 10-15 imagens de diferentes posições/ângulos
6. Clique em **"Treinar Modelo"** quando tiver amostras suficientes
7. Após o treinamento, clique em **"Ativar Modelo"** para usar nas inspeções

### 3. Estrutura de Arquivos

O sistema cria as seguintes pastas:

```
tubo-vision-capilar/
├── samples/              # Imagens capturadas
│   ├── 2508/            # Pasta do modelo 2508
│   ├── 3210/            # Pasta do modelo 3210
│   └── ...
├── models/              # Modelos treinados
│   ├── 2508.json       # Arquivo do modelo 2508
│   ├── 3210.json       # Arquivo do modelo 3210
│   └── active_model.json  # Indica qual modelo está ativo
├── settings/            # Configurações do sistema
│   └── selected_camera.json  # Câmera selecionada
└── debug_train/         # Arquivos de debug do treinamento
    ├── 2508/
    └── ...
```

## 🔧 Funcionalidades Técnicas

### Processamento de Imagem
- Redimensiona automaticamente para 530x530 pixels
- Aplica filtro Gaussiano para suavização
- Utiliza threshold OTSU para binarização
- Garante fundo preto e objeto branco

### Sistema de Câmera
- Detecta automaticamente: mudanças na câmera selecionada
- Suporte para múltiplos backends' (DirectShow, MSMF, FFMPEG)
- Reconexão automática em caso de falhas
- Buffer otimizado (1 frame) para reduzir latência

### Treinamento
- Cria assinatura estatística baseada nas amostras
- Utiliza z-threshold configurável (padrão: 3.0)
- Gera arquivos de debug para análise
- Detecta amostras inválidas automaticamente

## 📝 Dicas de Uso

1. **Qualidade das Amostras:** Capture imagens com boa iluminação e diferentes ângulos
2. **Quantidade:** Mínimo de 10 amostras, recomendado 15-20 para melhor precisão
3. **Consistência:** Mantenha a mesma distância da câmera para todas as capturas
4. **Modelo Ativo:** Sempre ative o modelo após o treinamento para usar nas inspeções

## 🐛 Solução de Problemas

### Câmera não inicia
- Verifique se a câmera não está sendo usada por outro programa
- Tente fechar e abrir novamente o Model Manager
- Verifique o arquivo `settings/selected_camera.json` para confirmar a câmera configurada

### Erro no treinamento
- Verifique se há pelo menos 5-10 imagens na pasta do modelo
- Confirme se as imagens não estão corrompidas
- Verifique os arquivos de debug em `debug_train/[nome_modelo]/`

### Modelo não ativo
- Certifique-se de clicar em "Ativar Modelo" após o treinamento
- Verifique se o arquivo `models/active_model.json` foi criado

## 🔄 Integração

O Model Manager se integra automaticamente com:
- Sistema de configuração existente
- Seleção de câmera (`settings/selected_camera.json`)
- Interface principal do TuboVision
- Sistema de assinaturas (`ai_module/signature.py`)

---

**Nota:** Este sistema foi criado para funcionar em conjunto com o TuboVision existente e utiliza as mesmas bibliotecas e dependências já configuradas no projeto.