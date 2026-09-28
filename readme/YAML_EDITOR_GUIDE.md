# 📝 Editor YAML Completo - TuboVision

## ✨ Nova Funcionalidade Implementada

Agora você pode **editar diretamente** todo o arquivo `config.yaml` através da interface gráfica!

## 🚀 Como Usar

### 1. **Acesse o Editor**
```bash
python run_tk.py
# Clique em "⚙️ Configurações" 
# Selecione uma configuração
# Clique em "📝 Editar Config YAML Completo"
```

### 2. **Funcionalidades do Editor**

| Recurso | Comando | Descrição |
|---------|---------|-----------|
| 🔍 **Validação** | F5 ou botão | Valida se o YAML está correto |
| 🎨 **Formatação** | Ctrl+F ou botão | Formata e organiza o YAML |
| 💾 **Salvar** | Ctrl+S ou botão | Salva mudanças |
| ↩️ **Resetar** | Botão | Volta ao YAML original |
| ❌ **Cancelar** | Esc ou botão | Fecha sem salvar |

### 3. **Interface Visual**

```
┌─────────────────────────────────────────┐
│ 📝 EDITOR YAML - Nome da Configuração   │
├─────────────────────────────────────────┤
│ [🔍 Validar] [🎨 Formatar] [↩️ Resetar]  │
├─────────────────────────────────────────┤
│                                        │
│  # Editor de Texto Completo            │
│  mode: "ONLINE"                        │
│  source: 0                             │
│  api_url: "http://localhost:8000/..."  │
│  turno: "1"                            │
│  # ... resto da configuração           │
│                                        │
├─────────────────────────────────────────┤
│               [💾 Salvar] [❌ Cancelar] │
└─────────────────────────────────────────┘
```

## 🛠️ O Que Você Pode Editar

### ⚙️ **Configurações Principais**
```yaml
mode: "ONLINE"                    # ONLINE, OFFLINE, CALIBRATION
source: 0                         # Câmera ou arquivo
api_url: "http://localhost:8000/api/inspections"
turno: "1"                        # Turno operacional
```

### 🎯 **Sensibilidade e Detecção**
```yaml
conf: 0.45                        # Confiança mínima (0.0-1.0)
iou: 0.45                         # IoU threshold
max_missing_frames: 25            # Frames perdidos permitidos
```

### 📐 **ROI (Região de Interesse)**
```yaml
roi:
  x1: 220                         # Coordenadas do retângulo
  y1: 10
  x2: 480  
  y2: 1070
```

### 📊 **Filtros e Qualidade**
```yaml
min_conf_for_track: 0.20          # Confiança mínima para tracking
min_box_area: 1200                # Área mínima da detecção
max_box_area: 2000000             # Área máxima
ok_conf_threshold: 0.75           # Threshold de aprovação
```

### 📸 **Evidências**
```yaml
evidence:
  save: true                      # Salvar imagens de evidência
  max_images_per_item: 6          # Máximo por item
  base_dir: "./evidencias"        # Diretório
```

### 🖥️ **Interface Visual**
```yaml
display:
  fullscreen: false               # Tela cheia
  scale: 1.0                      # Escala da imagem
  show_fps: true                  # Mostrar FPS
  banner_seconds: 2.0             # Tempo do banner

ui:
  sharpen: true                   # Filtro de nitidez
  sharpen_strength: 1.2           # Intensidade
  window_title: "TuboVision"      # Título da janela
  geometry: "1400x820"            # Tamanho da janela
```

## ✅ Validação Automática

O editor **valida automaticamente**:
- ✅ Sintaxe YAML correta
- ✅ Tipos de dados válidos  
- ✅ Estrutura de configuração
- ⚠️ Avisos para valores suspeitos
- ❌ Erros antes do salvamento

## 🔒 Segurança

- 🛡️ **Backup automático** antes de salvar
- 🔄 **Reset to original** a qualquer momento
- 💾 **Salvamento atômico** (tudo ou nada)
- 🚨 **Confirmação** para mudanças perigosas

## 🧪 Teste Rápido

```bash
# Ver estrutura completa do YAML
python test_yaml_editor.py --structure

# Testar interface
python test_yaml_editor.py --test
```

## 💡 Dicas de Uso

### 🔥 **Workflows Comuns**

1. **Ajuste Rápido de Sensibilidade:**
   ```yaml
   conf: 0.35        # Diminuir para mais detecções
   iou: 0.50         # Aumentar para menos sobreposição
   ```

2. **Mudança de ROI:**
   ```yaml
   roi:
     x1: 200         # Ajustar área de inspeção
     y1: 50
     x2: 500
     y2: 1000
   ```

3. **Configuração de Evidências:**
   ```yaml
   evidence:
     save: true
     max_images_per_item: 10     # Mais imagens para análise
     base_dir: "./evidencias"
   ```

### ⚡ **Shortcuts**
- `Ctrl+S` → Salvar
- `Ctrl+F` → Formatar YAML  
- `F5` → Validar
- `Ctrl+Z` → Desfazer (editor)
- `Ctrl+Y` → Refazer (editor)

## 🚨 Importante

⚠️ **Sempre validate antes de salvar**
⚠️ **Faça backup das configurações importantes**  
⚠️ **Teste mudanças em ambiente de desenvolvimento**

---

✅ **Agora você tem controle total sobre todas as configurações através da interface gráfica!**