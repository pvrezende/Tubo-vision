# Engenharia e OEE — TuboVision

Atualizado em 05/10/2026, conforme definição operacional do usuário.

## Operação e identificação

Cada capilar passa uma única vez pela esteira. Não há fluxo de reteste nesta operação.
A sequência existente é crescente por lado e por dia; o ID completo contém modelo,
lado, data e número. O contador é persistido ao reservar o número. Uma reserva pode
produzir lacuna se a inspeção for cancelada; isso não autoriza reutilizar o número.
O mesmo ID reenviado à API não deve criar nova inspeção. O relatório também evita
contar registros repetidos com a mesma instância, lado e ID.

## Como usar

1. Atualizar a dashboard e abrir **Engenharia / Metas**.
2. Informar responsável e motivo/observação da alteração.
3. Cadastrar o modelo e seu ciclo ideal em **segundos por peça**.
4. Criar um planejamento com lado A ou B, modelo, início, fim, meta em peças e ciclo.
5. Para pausas planejadas, cadastrar intervalos separados. Para outro modelo no mesmo
   lado, cadastrar outro intervalo. A e B podem trabalhar simultaneamente.
6. Para corrigir um plano, clicar em **Revisar**, informar motivo e salvar. Para
   cancelar, alterar a situação para **Cancelado** e salvar. O histórico permanece.
7. Abrir **Relatório OEE**, selecionar datas/turno/lado e gerar. Imprimir pelo botão
   **Imprimir / PDF**, usando a impressão ou salvamento em PDF do navegador.

Os horários são locais de Manaus. Um intervalo pode atravessar a meia-noite e ter
até 24 horas. Planejamentos ativos sobrepostos no mesmo lado são recusados.

## Fórmulas e recortes

- Disponibilidade = tempo EM_PRODUCAO dentro do planejamento / tempo planejado consultado.
- Performance = soma(ciclo ideal do plano × peças do modelo no plano) / tempo em operação.
- Qualidade = peças aprovadas / peças no planejamento.
- OEE = produto dos três fatores, convertido para porcentagem.
- Atingimento da meta = peças no planejamento / meta integral, somente na consulta
  completa dos planos. Meta e ciclo são referências independentes.

A e B nunca são somados como se fossem uma produção única. Modelos diferentes usam
seus próprios ciclos. Não é calculada média simples dos percentuais dos planos.
Data, turno e momento da emissão limitam os intervalos. Horas futuras não são
contadas como paradas. Na consulta parcial a meta integral é mostrada, sem rateio
arbitrário. Turno 3 usa as duas faixas da data civil (00:00–07:00 e 23:27–24:00).

Peças fora dos planos aparecem separadamente. Modelo diferente do previsto impede
performance/OEE. Lacunas ou sobreposição de estados dentro do planejamento impedem
cálculos dependentes de tempo confiável. Ausência de dados não significa parada.
Denominadores nulos aparecem como indisponíveis, não como 0%. Performance acima de
100% não é artificialmente limitada: o relatório sinaliza revisão de referências.

## Histórico

O ciclo padrão do modelo é copiado para cada plano. Alterar o padrão não modifica
planos salvos. Alterar explicitamente um plano anterior muda o relatório correspondente,
e gera revisão com responsável, motivo e horário. O relatório mostra a revisão da
engenharia e de cada plano para rastreabilidade.

A área segue o acesso já existente da dashboard; o nome do responsável é declarado
no formulário e não representa autenticação ou permissão exclusiva de engenharia.

## Implementação e validação

- API: engineering.py (cadastros e revisões), oee.py (cálculos), production_report.py.
- Banco: oee_registry e oee_revisions. Gravação serializada com bloqueio da linha
  central; revisão esperada evita sobrescrever uma sessão concorrente.
- Dashboard: Engineering.jsx e ProductionReport.jsx, layout móvel e impressão.
- Testes: test_engineering_api.py (SQLite isolado), test_oee.py e test_production_report.py.
- Atualização da API e build da dashboard; nenhuma alteração no executável Python
  necessária para esta entrega.
