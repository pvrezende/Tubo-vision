[Início](../../README.md) / Instalação

# Manual de instalação em um PC novo

Este roteiro prepara uma estação Windows a partir da `main`. Para ligar um posto pronto, siga o [manual do operador](operador.md). Os comandos usam PowerShell. Execute um bloco por vez e corrija qualquer erro antes de avançar.

## 1. Preparar o posto

- Instale Git, Python 3.12 de 64 bits com Tkinter, Docker Desktop com contêineres Linux e o driver das interfaces seriais dos Arduinos. Use uma versão do Docker Compose que reconheça `!override`.
- Confira data, hora e fuso de Manaus. Identifique a câmera e a porta serial de cada lado no Windows.
- Obtenha por canal privado a configuração da estação, o acesso ao servidor, o certificado validado e o volume de credenciais. Separe o backup do cadastro de administradores e dos contadores de peças.
- Se o PC substituir outro, mantenha a estação anterior parada durante a entrada em operação. Evite duas estações publicando o mesmo catálogo.
- Reserve uma pasta vazia em que o usuário da estação possa gravar. Não clone sobre uma instalação existente.

```powershell
git --version
py -3.12 --version
docker version
docker compose version
```

O comando `docker version` deve apresentar cliente e servidor. Se aparecer só o cliente, abra o Docker Desktop e aguarde.

## 2. Instalar a aplicação de visão

Na pasta que vai receber o projeto, execute os comandos abaixo.

```powershell
git clone --branch main https://github.com/pvrezende/Tubo-vision.git
Set-Location .\Tubo-vision
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\ai_module\requirements.txt
.\.venv\Scripts\python.exe -c "import tkinter, cv2, numpy, PIL, yaml, requests, serial; print('Dependencias OK')"
```

A partir daqui, abra o PowerShell na raiz do projeto, onde fica `docker-compose.yml`. O Python da visão roda no Windows. A API, o middleware, o painel e a cópia do catálogo rodam no Docker.

## 3. Configurar a instalação privada

Em um clone novo, prepare os arquivos sem substituir os existentes.

```powershell
if (!(Test-Path .\.env)) { Copy-Item .\api\.env.elgin.example .\.env }
if (!(Test-Path .\api\.env)) { Copy-Item .\api\.env.example .\api\.env }
if (!(Test-Path .\docker-compose.override.yml)) { Copy-Item .\compose.elgin.yml .\docker-compose.override.yml }
```

1. Preencha os campos vazios do `.env` da raiz com os valores privados entregues à instalação. Confira a configuração da API em `api/.env`. O exemplo da API contém parâmetros de teste. O arquivo de sobreposição seleciona a operação no SQL Server.
2. O administrador deve disponibilizar no Docker o volume externo indicado pela configuração privada. A aplicação procura nele os arquivos `elgin_password` e `elgin_cert`. Confira a identidade do certificado por canal confiável. O aplicativo recusa uma impressão diferente da configurada.
3. O servidor precisa estar preparado com as tabelas operacionais, permissões e cadastro inicial de OEE. A API valida a estrutura. O monitor precisa das tabelas do catálogo ou de autorização para criá-las. Não repita uma migração histórica para instalar um cliente.
4. Não publique os arquivos privados, o conteúdo do volume ou a saída completa de `docker compose config`. O DBeaver é opcional.

```powershell
docker compose config --services
docker compose build api middleware
```

A lista deve incluir `api`, `middleware`, `dashboard` e `vision-backup`. Se aparecer apenas o ambiente local de testes, confira a pasta e o arquivo de sobreposição. Interrompa a instalação até a seleção estar correta.

## 4. Recuperar o catálogo antes da primeira partida

**Ainda não abra o inicializador e não execute a subida de todos os serviços.** O monitor envia arquivos do PC para o servidor. Um clone pode conter modelos antigos.

O Compose monta `ai_module/ngrejeito_config.json` como arquivo. Se o clone ainda não o contém, evite que o Docker crie um diretório com esse nome. Use o arquivo da estação anterior ou, apenas para a exportação, crie um arquivo provisório vazio.

```powershell
if (!(Test-Path .\ai_module\ngrejeito_config.json)) {
    New-Item -ItemType File -Path .\ai_module\ngrejeito_config.json
}
if (!(Test-Path .\ai_module\ngrejeito_config.json -PathType Leaf)) {
    throw 'O caminho do arquivo de rejeicao precisa ser corrigido.'
}
docker compose run --rm --no-deps vision-backup python -m vision_backup list
```

Escolha a revisão aprovada com a equipe de processo. Siga a [recuperação do catálogo](manutencao.md#recuperar-o-catálogo) até concluir a comparação, mantendo o monitor parado. O arquivo provisório deve ser substituído pelo recuperado antes de operar. Se não houver revisão confiável, solicite o pacote validado da estação. Não use os modelos do Git como autorização para produzir.

Recupere separadamente o acesso administrativo e os contadores diários. Confira a sequência do último ID de cada lado para evitar reutilização. Preserve a fila antiga e reconcilie os registros antes de reenviar pendências. Não copie dados pendentes indiscriminadamente.

## 5. Validar serviços e iniciar a visão

```powershell
docker compose up -d api middleware dashboard
docker compose ps
Invoke-RestMethod http://localhost:8000/api/health
Invoke-RestMethod http://localhost:8001/health
```

Aguarde o carregamento do [painel](http://localhost:8082/). Confira dados conhecidos. Um retorno de saúde indica que o serviço responde, mas não comprova a gravação no servidor.

Após validar o catálogo, inicie o monitor e a primeira janela.

```powershell
docker compose up -d --no-deps vision-backup
docker compose logs --tail 20 vision-backup
.\.venv\Scripts\python.exe .\ai_module\run_app.py --line 1
```

Abra o lado B por **+ Nova linha**. Confira a associação câmera, Arduino, região de inspeção, faixa e modelo de cada lado. Valide o [roteiro de aceitação](manutencao.md#aceitação) antes da liberação.

## 6. Criar o atalho para o operador

Com a visão encerrada, execute na raiz do projeto.

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller .\Abrir_TuboVision.spec
```

No Explorador, crie na área de trabalho um atalho para `dist\Abrir_TuboVision.exe`. Mantenha o executável na pasta do projeto e nomeie o atalho **Abrir_TuboVision - Atalho**. Ele depende do projeto e do ambiente Python. Teste a abertura com o usuário do posto e confirme que o inicializador encontrou a pasta correta.

Para iniciar sem gerar o executável, use `.\.venv\Scripts\python.exe .\Abrir_TuboVision.py` em uma estação já configurada.
