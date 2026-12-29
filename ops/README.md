# Catálogo de visão da estação

O serviço vision-backup usa a imagem local da API e o volume externo de credenciais Elgin. Para uma estação nova, primeiro provisione a imagem, a conexão com o SQL e o certificado. Recupere a revisão antes de ativar o monitor em uma instalação vazia.

- Iniciar apenas o monitor com `docker compose up -d --no-deps vision-backup`.
- Consultar as revisões em UTC com `docker compose exec -T vision-backup python -m vision_backup list`. Se o monitor estiver parado, use `docker compose run --rm --no-deps vision-backup python -m vision_backup list`.
- Verificar uma revisão contra o PC com `docker compose exec -T vision-backup python -m vision_backup verify 1`. Substitua 1 pela revisão desejada.
- Acompanhar erros com `docker compose logs --tail 20 vision-backup`. A saúde do serviço indica ciclos recentes sem erro. Sem mudanças locais, ele não consulta o SQL.
- Na raiz do projeto, execute `.\ops\Recuperar-Modelos.ps1 -Revision 1` para exportar uma revisão em pasta nova no perfil do Windows. O script valida os arquivos e não altera a estação.
- Para aplicar, pare as inspeções e o monitor, preserve as pastas atuais e confira as câmeras, portas, regiões e faixas da revisão. Substitua o catálogo models integralmente, copie apenas os arquivos recuperados de configs e ngrejeito_config.json para ai_module. Preserve credenciais e contadores locais. Valide A e B antes de liberar a produção e reative o monitor.

A estação envia o estado estável a cada alteração detectada. Alterações intermediárias entre ciclos ou durante uma indisponibilidade podem ser consolidadas. O SQL mantém revisões e conteúdo deduplicado sem expurgo automático. Monitore espaço e mantenha backup independente. Os arquivos de evidência, credenciais, contadores diários, logs e filas não integram o catálogo. Não há atribuição automática de revisão a cada peça.

## Instalação em outra estação

Copie compose.elgin.yml para docker-compose.override.yml. Preencha um .env privado na raiz usando as chaves vazias de api/.env.elgin.example. Configure também api/.env localmente para o Compose base. O volume Docker externo indicado por ELGIN_SECRET_VOLUME deve conter elgin_password e elgin_cert. Valide a impressão SHA-256 do certificado por canal confiável. Nunca versione esse volume ou os valores locais. Use docker compose build api middleware antes da primeira instalação.

A migração histórica em sync-elgin/migrar_direto.py é separada do serviço de catálogo. Forneça SOURCE_HOST, SOURCE_NAME, SOURCE_USER e SOURCE_PASSWORD somente no ambiente da migração. Não execute uma nova carga em uma base já migrada.
