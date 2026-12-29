[Início](../../README.md) / Operação

# Manual do operador

Use este roteiro no computador já preparado. As ações de máquina seguem o procedimento de operação da fábrica. Não faça intervenções mecânicas pelo software.

## Iniciar o turno

1. Confira se o posto foi liberado para operação. Ligue o PC e entre no Windows com o perfil da estação.
2. Clique duas vezes em **Abrir_TuboVision - Atalho**. Aguarde a abertura do painel e da visão. Evite abrir outra cópia enquanto a primeira carrega.
3. Na primeira janela, confira **Linha 1 – Esteira 1**. Ela corresponde ao lado A.
4. Se a janela do lado B ainda não estiver aberta, clique em **+ Nova linha** na primeira janela. Selecione a câmera livre do lado B. Verifique se a nova janela mostra **Linha 2 – Esteira 2**.
5. Se o navegador não abrir, acesse [o painel da estação](http://localhost:8082/). Se houver aviso de falha do Docker ou da API, informe a manutenção antes de produzir.

## Antes de produzir

| Conferência | Resultado esperado |
| --- | --- |
| Visão | Cada janela mostra a esteira correta, com vídeo ao vivo, foco e área de inspeção visível. |
| Modelos | O modelo ativo e a miniatura correspondem à peça programada para aquele lado. A e B podem ter modelos diferentes. |
| Conexões | Em **Config**, consulte o monitor USB. Confira câmera e Arduino do respectivo lado. |
| Painel | Em **Visão geral**, selecione a data correta e todos os modelos e turnos para conferir as duas linhas. Verifique horários recentes. |
| Teste de referência | Conforme o procedimento da fábrica, passe uma peça aprovada e uma reprovada conhecidas por lado. Confira a decisão, o registro e a rejeição física esperada. |

Se a câmera mostrar o lado oposto, faltar gabarito ou um teste der resultado inesperado, suspenda a liberação do lado afetado. Registre o ID da peça, o lado, o modelo e a hora. Não ajuste percentuais para fazer a peça passar.

## Troca de modelo

1. Com a troca autorizada e a linha preparada, abra **Modelos** na janela do lado desejado.
2. Selecione o código da ordem de produção. Quando solicitado, a liderança deve autorizar a alteração na janela correspondente.
3. Confira a quantidade de referências e amplie a primeira imagem para verificar o gabarito. Não use **Salvar referência** para trocar de modelo.
4. Confira o nome no topo da janela e no painel. Repita a conferência com peças conhecidas. Verifique também o lado que permaneceu em operação.

## Consultar uma reprovação

Em **Resultados das inspeções**, escolha data, turno, modelo e lado. Selecione **Somente reprovados**. Localize o ID, consulte **Ver detalhes** e abra **Ver evidência**. Feche a imagem pelo **X** e retorne à lista. Para investigar peças aprovadas, troque o filtro para **Somente aprovados**.

Ao comunicar uma falha, informe horário, lado, modelo, ID e mensagem da tela. Não envie credenciais nem fotos de telas de configuração privada.

## Encerrar o turno

1. Finalize a alimentação de peças e siga o procedimento de parada da fábrica. Aguarde a última inspeção.
2. Confira no painel o último ID de cada lado. Se faltar resultado, mantenha a estação disponível e acione a manutenção.
3. Se o posto for encerrado, use **Fechar linha 2** na primeira janela e depois **Sair**. Confirme o fechamento das janelas.
4. Fechar o navegador não encerra os serviços. Deixe o Docker disponível para a cópia do catálogo. Desligue o PC apenas conforme a rotina da unidade.

[Problemas de inicialização e recuperação](manutencao.md)
