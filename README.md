# TuboVision

Inspeção visual e geométrica de capilares em duas esteiras. A linha 1 corresponde ao **lado A** e a linha 2 ao **lado B**. Cada janela usa sua própria câmera e pode operar com um modelo diferente.

| Preciso de ajuda para… | Guia |
| --- | --- |
| Iniciar o turno, conferir A e B ou encerrar a operação | [Manual do operador](docs/manuais/operador.md) |
| Preparar um PC novo e criar o atalho | [Manual de instalação](docs/manuais/instalacao.md) |
| Diagnosticar falhas, verificar a cópia ou recuperar o catálogo | [Manual de manutenção e recuperação](docs/manuais/manutencao.md) |

## Início rápido no PC já configurado

1. Abra **Abrir_TuboVision - Atalho** na área de trabalho. O inicializador tenta abrir o Docker Desktop, os serviços, o painel e a aplicação de visão. Aguarde a conclusão.
2. Se a segunda janela estiver fechada, clique em **+ Nova linha** na linha 1 e escolha a câmera do lado B.
3. Abra o [painel local](http://localhost:8082/). Confira a data, os dois lados online e os modelos indicados nas janelas.
4. Siga a [conferência antes da produção](docs/manuais/operador.md#antes-de-produzir). A janela da câmera pode abrir mesmo se os serviços falharem.

Se faltar o atalho, consulte a [partida manual](docs/manuais/manutencao.md#partida-manual). Em um computador novo, comece pela instalação. O inicializador não cria o ambiente Python, as imagens de produção ou os acessos privados.

## Onde ficam os dados

| Componente | Função |
| --- | --- |
| Windows, Python e OpenCV | Captura, comparação com o gabarito e comandos aos Arduinos. |
| API e middleware no Docker | Gravação de resultados, estado das linhas, eventos e acesso às evidências. |
| SQL Server da Elgin | Registros operacionais, planejamento e revisões do catálogo. |
| `ai_module/models/` e `ai_module/configs/` | Arquivos de trabalho dos dois lados. O serviço `vision-backup` salva uma seleção no servidor. |
| `ai_module/evidences/` e `ai_module/pending_api_results/` | Fotos e envios pendentes na estação. Exigem preservação separada. |
| MySQL local | Ambiente de testes ou arquivo legado. Não assume a gravação automaticamente. |

[Arquitetura em PDF](docs/arquitetura/TuboVision.pdf) · [Diagrama em imagem](docs/arquitetura/TuboVision.png) · [Operação do catálogo](ops/README.md)

A integração com o MES depende de homologação. A disponibilidade dos registros no servidor, por si só, não confirma recebimento pelo MES.

## Para quem mantém o projeto

Use o [repositório oficial](https://github.com/pvrezende/Tubo-vision) em uma pasta separada da estação em produção. Antes de qualquer atualização, preserve configurações, referências e dados locais. Evite publicar arquivos privados, capturas de conexão, certificados ou saídas completas do Compose. Revise individualmente os arquivos de cada commit.
