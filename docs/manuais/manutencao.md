[Início](../../README.md) / Manutenção

# Manual de manutenção e recuperação

Trabalhe na raiz da instalação correta. Antes de intervir, registre o lado, o modelo, a hora e o último ID. Combine a parada com a operação. Preserve os arquivos atuais antes de substituir qualquer dado.

## Partida manual

Para um posto já configurado e com o catálogo validado, abra o Docker Desktop. No PowerShell, confira o ambiente e os serviços.

```powershell
docker compose config --services
docker compose ps
```

Confirme a presença de `api`, `middleware`, `dashboard` e `vision-backup`. Se faltar o monitor, verifique a configuração privada na [instalação](instalacao.md). Se os serviços estiverem parados, execute os comandos abaixo.

```powershell
docker compose up -d
docker compose ps
Invoke-RestMethod http://localhost:8000/api/health
Invoke-RestMethod http://localhost:8001/health
Start-Process http://localhost:8082/
```

Somente se a visão ainda estiver fechada, execute `.\.venv\Scripts\python.exe .\ai_module\run_app.py --line 1`. Mantenha o terminal aberto. Use **+ Nova linha** para o lado B. Evite processos duplicados.

## Diagnóstico

| Sintoma | Conferência e ação |
| --- | --- |
| Docker indisponível | Verifique `docker version` e aguarde o servidor do Docker Desktop. |
| Painel em branco | Confira `docker compose ps` e `docker compose logs --tail 40 dashboard`. O painel pode ainda estar compilando. |
| Câmera funciona, painel parado | Confira os dois testes HTTP da partida manual. Compare a hora do painel, os filtros e o último ID. Consulte `docker compose logs --tail 40 api middleware`. |
| Apenas um lado online | Abra as duas janelas, confirme os identificadores de linha, os modelos e a câmera de cada uma. Verifique o monitor USB e a atualização no painel. |
| Falha de gravação ou certificado | Confirme horário, rede, volume privado e certificado com o administrador. Preserve a fila. Não desative a validação do certificado. |
| Evidência não abre | Confira o arquivo em `ai_module/evidences/` e a disponibilidade do middleware. O caminho registrado no servidor não recupera uma foto apagada. |
| Contagem de gabaritos divergente | Confira os PNGs de `ai_module/models/<modelo>/refs/`. Ao listar ou carregar, a aplicação atualiza a contagem do cadastro válido. Compare com uma revisão anterior antes de restaurar imagens. |
| Monitor de cópia com falha | Confira `docker compose logs --tail 30 vision-backup`. Verifique os arquivos JSON, YAML e PNG, o acesso ao volume e as permissões no servidor. |

Revise os logs antes de compartilhá-los. Para reiniciar somente o monitor após corrigir uma falha, use `docker compose restart vision-backup`. Não remova volumes para resolver erros de inicialização.

## O que preservar

| Local | Conteúdo |
| --- | --- |
| `ai_module/models/` | Pastas de modelo, cadastro e PNGs de referência. Catálogo comum aos lados A e B. |
| `ai_module/configs/` | Faixas, regiões, câmeras, turnos e ajustes. A cópia automática inclui uma seleção desses arquivos. |
| `ai_module/ngrejeito_config.json` | Configuração do rejeitador incluída na cópia. |
| `ai_module/configs/vision_admin.sqlite3` e `daily_piece_ids_*.json` | Administração local e contadores. Preserve separadamente, com acesso restrito. |
| `ai_module/evidences/` e `ai_module/pending_api_results/` | Evidências e pendências. Não fazem parte da revisão do catálogo. |
| Configuração privada e volume externo | Necessários para reconectar a estação. Mantenha sob custódia autorizada, fora do Git. |

O monitor compara o catálogo aproximadamente a cada 30 segundos e confirma a estabilidade antes do envio. Alterações intermediárias podem ser agrupadas. A estação continua lendo seus arquivos locais. O servidor não substitui automaticamente o catálogo do PC. O estado `healthy` não garante que uma revisão específica chegou ao servidor.

## Recuperar o catálogo

1. Encerre a visão dos dois lados. Em uma instalação em uso, pare apenas o monitor com `docker compose stop vision-backup`. Em um clone novo, complete primeiro a preparação do [manual de instalação](instalacao.md).
2. Faça uma cópia integral da situação atual em local protegido, fora do repositório. Inclua o catálogo, as configurações e o arquivo do rejeitador. Não avance sem uma opção de retorno.
3. Consulte as últimas 30 revisões em horário UTC e escolha a revisão aprovada. Não presuma que a última está correta.

```powershell
docker compose run --rm --no-deps vision-backup python -m vision_backup list
```

4. No mesmo PowerShell, informe o número da revisão. A exportação cria uma pasta nova no perfil do Windows e valida os arquivos. Se houver erro, não use a pasta parcial.

```powershell
[long]$revisao = Read-Host 'Numero da revisao aprovada'
.\ops\Recuperar-Modelos.ps1 -Revision $revisao
```

5. Abra a pasta indicada pelo script. Confira `models`, `configs` e `ngrejeito_config.json`. Compare as faixas por linha e modelo em `inspection_settings.json` e as áreas de inspeção. Verifique câmeras e portas seriais no PC de destino.
6. Com a estação parada, guarde a pasta antiga `ai_module/models` fora do projeto. Copie a pasta `models` recuperada inteira para `ai_module`. Misturar pastas pode reintroduzir gabaritos removidos. Copie os arquivos recuperados de `configs` para `ai_module/configs` sem apagar os demais. Copie o arquivo do rejeitador para `ai_module`.
7. Compare a estação com o servidor, mantendo o monitor parado.

```powershell
docker compose run --rm --no-deps vision-backup python -m vision_backup verify $revisao
```

A saída `verified` confirma igualdade dos arquivos incluídos. Se falhar, investigue as diferenças antes de reativar o monitor. Para desfazer, recoloque os arquivos preservados no passo 2 e confira o estado anterior. Não altere as porcentagens para compensar uma referência divergente.

Em um PC novo, retorne à [instalação](instalacao.md). No posto existente, execute `docker compose up -d --no-deps vision-backup` e siga a partida manual. Ao restaurar uma versão antiga, o monitor pode registrar o conteúdo restaurado como uma nova revisão.

## Aceitação

- [ ] O painel apresenta as duas linhas, hora recente e modelo correto por lado.
- [ ] Câmeras, portas e regiões de inspeção correspondem às esteiras físicas.
- [ ] A liderança conferiu as faixas de aprovação de A e B e os gabaritos.
- [ ] Peças conhecidas foram aprovadas ou reprovadas conforme esperado em ambos os lados. A rejeição física foi conferida segundo o procedimento da fábrica.
- [ ] Para cada teste, há um único registro correspondente no servidor. Compare ID, linha, modelo, horário e resultado com o painel. Abra a evidência.
- [ ] Consulte `docker compose exec -T vision-backup python -m vision_backup list` e verifique a revisão atual com `docker compose exec -T vision-backup python -m vision_backup verify $revisao`, definindo a variável com o número atual.
- [ ] Se houver envios pendentes, deixe os serviços disponíveis e confira a reconciliação. Não apague a fila manualmente.

## Atualizar uma instalação existente

Prepare a nova versão em pasta separada. Compare os pré-requisitos e preserve os arquivos privados, modelos e configurações antes da troca. Não faça uma atualização automática sobre os arquivos da máquina. Em uma janela de manutenção, reconstrua as imagens se o código da API ou do middleware mudou. Confira a revisão do catálogo antes de reativar a cópia. Guarde a instalação anterior até concluir os testes.

[Detalhes técnicos do catálogo](../../ops/README.md) · [Manual do operador](operador.md)
