# Painéis e faixa

O que a faixa acima do prompt e os painéis do AiDW mostram, de onde vem cada dado e o que os agentes gravam para isso (o
mod `aidw-mods`, só no Claude Code). Os mods em geral estão em [mods.md](mods.md).

A faixa vale em todo contexto. Os painéis e os botões da faixa somem no contexto que os desliga (`[mods] panel = false`
no `context.toml`); dentro deles, cada aba só aparece quando há o arquivo que ela lê.

## Princípios

- **Simples e no padrão do app do Claude:** sem molduras, exceto os cartões de provedor; o tamanho da letra e o espaço dão a hierarquia, um traço fino separa as linhas.
  O laranja do Claude só marca o que está acontecendo agora ou espera você. Só as etiquetas têm fundo.
- **Nada abre sozinho:** os painéis abrem pelo botão da faixa ou pelo comando. Sem toasts nem notificações próprias.
- **Feito para o app desktop.** O terminal recebe a mesma informação num desenho mais simples (barras ▰▱, teclas).
- **Os painéis da demanda só informam:** toda decisão (manter ou descartar um achado, o resultado de um passo manual,
  o que publicar, aprovar uma PR, responder uma dúvida, comentar no card) é feita no chat, com o orquestrador e o
  agente da etapa. Nenhum painel da demanda tem botão de decisão nem campo de resposta. O painel Provedores
  ([Provedores](#provedores)) é a exceção: tem o interruptor de ligar/desligar dos provedores de CLI da máquina.
- **Sem orçamento de tokens nem limite de rodadas** em nenhuma tela: a demanda itera até terminar.
- **Cores** vêm do tema do Claude, então acompanham o modo claro e o escuro: laranja = agora ou espera você; azul = com o
  time, a QA ou o UX (na faixa, laranja é o contexto da demanda e azul é o que espera você); amarelo = atenção (barras a partir de 75%, voltou do time ou da QA, implementado sem teste);
  vermelho = a partir de 90%, falhou; verde = coberto, corrigido, passou, concluída; roxo = dúvida.

## Faixa

```text
US 1234  Revisão  Acme  Espera você              Contexto ▰▰▱▱▱ 41%, 82k   7d 58%   5h ▰▰▰▰▰ 91%, renova 16:40
──────────────────────────────────────────────────────────────────────────────────────────────────────────────
● Coder  Sonnet medium              fix r1                                                     184k, 2m10s
● Busca  DeepSeek v4.1 Flash high   E2   editou calc.py                                          42k, 1m12s
                                                              Diff  Geral  Métricas  Testes e Review 4
```

1. **A demanda e o consumo:** AiDW, o id, a etapa atual (com o uso na frente quando não é desenvolvimento: "Revisão de
   PR · Revisão final"), o **contexto da demanda** (em laranja; **Sem contexto**, em cinza, com `-NC`) e, em azul, **Espera você** quando a etapa é sua (`HUMAN_APPROVAL`, aprovação do plano, triagem, sua
   revisão de código, teste manual, PR, revisão final); do outro lado, o contexto em % da janela em que o Claude compacta a conversa (a mesma conta do medidor do app) com os
   tokens, e as janelas 7d e 5h.
2. **Os agentes rodando**, uma linha por agente (nome, modelo e effort, label da tarefa, tokens da última resposta,
   tempo), com o ponto laranja. Quando não cabem na altura, a última linha resume o resto. Sem agente, nada aparece.
   Com o OpenCode ligado, cada execução da CLI também vira uma linha: os tokens são o total até o
   momento e ela mostra ainda a última ação concluída ("editou calc.py"). Atualiza a cada 5 s.
3. **Os botões**, numa linha só à direita: **Diff** (quando a demanda tem repositório: roda `/aidw diff`, o diff do
   app vai para o próximo repositório da demanda); **Geral**; **Métricas** (quando há delegação ou turno do orquestrador
   gravado); **Provedores** (os provedores de CLI da máquina, em toda demanda); **Testes e Review** (quando a demanda
   tem revisão, roteiro ou comentários de PR; **Dúvidas** no levantamento), com o número do que ainda espera decisão.

- Uso: cinza até 74% (só o contexto tem barra), amarelo de 75% a 89%, vermelho a partir de 90%. A partir de 75%, o 7d e o 5h mostram a hora
  local em que a janela renova ("91%, renova 16:40"); em 100%, "limite, volta 16:40". Além do Claude, um provedor de CLI
  ligado só aparece na faixa quando a pior janela dele chega a 75% ("Codex 5h 82%"), na cor do nível.
- **Provedores ao passar o mouse:** com algum provedor de CLI ligado, o mouse sobre o consumo mostra um bloco por provedor
  ligado, na ordem OpenCode, Codex, Antigravity, com um traço fino entre eles. O OpenCode mostra a cota do plano Go (5h, 7d
  e mês, em % usada e quando renova, com o cabeçalho "Renovação" só no primeiro bloco) e os tokens de hoje e dos últimos 7
  dias nesta máquina (`aidw.py providers --usage`, a cada 5 min). Os outros mostram as janelas que tiverem (5h, 7d, 30d);
  provedor sem cota mostra o nome e o motivo curto. A cota do OpenCode é consultada em `opencode.ai` com o login salvo no
  OpenCode (`opencode auth export`), que não é gravado nem exibido. Com o login vencido, ela some do cartão até o OpenCode
  renová-lo na próxima execução. Sem provedor ligado, não há hover.
- Dados: contexto e janelas de uso vêm da sessão (as janelas só em conta de assinatura); agentes rodando, do próprio mod;
  os do OpenCode, do `worker-live-<pid>.json` que o `delegate` mantém na pasta da demanda enquanto roda.
- Antes de haver demanda (`/aidw go` com um pedido livre), a faixa diz "sem demanda ainda"; ela muda para a demanda em
  até 5 segundos depois da criação.
- A faixa some em `DONE`; **`/strip`** esconde e mostra.

## Painéis

| Painel | Botão / comando | Desenvolvimento | Revisão de PR | Levantamento |
|---|---|---|---|---|
| Geral | **Geral** · `/panel [aba]` | mapa, critérios e regras | mapa | mapa, card × código, estimativa |
| Métricas | **Métricas** · `/metrics` | consumo | consumo | consumo |
| Provedores | **Provedores** · `/providers` | os provedores de CLI da máquina e suas cotas | igual | igual |
| Testes e Review | **Testes e Review** · `/review-tests` | abas Revisão · Testes | Comentários | vira **Dúvidas** |

O uso (desenvolvimento, revisão de PR, levantamento) vem dos arquivos da demanda; os modos enxutos (pergunta,
investigação, card novo, revisão da base), do prefixo do id da demanda (`ask-`, `inv-`, `card-`, `kb-review-`, `ref-`, `exp-`). Uma
demanda que fechou o levantamento e seguiu já aparece como desenvolvimento, mesmo antes de o plano ser gravado. O painel
Provedores não precisa de demanda e também abre fora do modo orquestrador.

- **Cada painel é um pane próprio** ("AiDW · Geral", "AiDW · Métricas", "AiDW · Provedores", "AiDW · Testes e Review"
  ou "AiDW · Dúvidas");
  com dois ou mais abertos, o app mostra abas entre eles. Ao sair do modo orquestrador, os painéis da demanda fecham.
  Numa janela estreita demais o painel não abre e o comando diz por quê.
- **`/panel <aba>`** abre o painel que tem a aba: `review`, `tests`, `comments`, `questions` (ou `revisao`, `testes`,
  `comentarios`, `duvidas`) abrem Testes e Review; `metrics` abre Métricas; qualquer outra coisa abre a Geral.
- **Cabeçalho único:** tipo e número, a situação (`espera você`, `Code review · com o time` em azul,
  `Pausada`, `Concluída` em verde) e o título do card.
- **Abas** (só em Testes e Review, e só com duas ou mais): ao lado do nome, em laranja, o que ainda espera decisão. Aba
  sem dados fica oculta. O painel abre na primeira aba com pendência. No terminal, as teclas `1`, `2`… e `r` (atualizar)
  funcionam; no app, as abas são só clique.

### Etapas

O progresso tem dois grupos: **AiDW** e **Time e QA**.

| Uso | AiDW | Time e QA |
|---|---|---|
| Desenvolvimento | Entendimento · Plano · Sua aprovação · Implementação · Revisão · Sua revisão · Testes · PR | as do contexto (ex.: Validação UX) · Code review · Testes QA · Concluída |
| Revisão de PR | Entendimento · Preparação · Revisão · Revisão final · Concluída | — |
| Levantamento | Entendimento · Exploração · Estimativa · Revisão final · Concluída | — |
| Pergunta, Investigação, Card novo, Revisão da base | Entendimento · Exploração · Resposta · Concluída | — |

As etapas de fora que o contexto acrescenta (`[[workflows.external_steps]]`) entram só na demanda que passa por elas
(`demand set --extra-step`). As etapas do fluxo antigo caem na fase equivalente.

## Provedores

Os provedores de CLI desta máquina; não precisa de demanda e também abre fora do modo orquestrador, a não ser que o
contexto tenha `[mods] panel = false`.

- **Cartões:** um cartão arredondado por provedor, numa grade de duas colunas que quebra para uma no painel estreito.
  **Claude** tem a borda laranja e não tem botão. O provedor ligado tem a borda da linha, o nome, o botão **Desligar**, as
  funções atuais em letra pequena e apagada (o Claude começa por "orquestrar, planejar e revisar" e soma as dele; "sem
  função" quando não há) e as cotas. O provedor desligado fica apagado, continua mostrando a versão e mostra só o nome e
  **Ligar**; bloqueado ou não instalado mostra o motivo em vez do botão.
- **Versão e atualização:** uma linha pequena e apagada por cartão mostra a versão instalada. `available` mostra
  `0.179.0 → 0.180.0` com **Atualizar**; `waiting` diz "atualiza quando não estiver em uso"; `major` avisa sem botão;
  `error` mostra o motivo curto em letra apagada com **Atualizar**; `unknown` (Antigravity) mostra a versão e
  **Atualizar**; `self`, `current` e `updated` mostram só a versão; sem versão não mostra nada. Os modelos que
  apareceram desde a última checagem aparecem como `novo: gpt-6.2-terra` (até dois, depois `+N`) em cor de destaque
  discreta.
- **Atualizar** roda `aidw.py updates run --provider <nome> --json` (limite de 10 minutos, o máximo do host), mostra `atualizando…` no
  cartão, não bloqueia as outras ações do painel e, ao terminar, relê a lista; um por provedor de cada vez. No rodapé,
  **Última checagem: 22:40** traz a mais recente entre os provedores e **Checar agora** roda
  `aidw.py updates check --json`.
- **Quem faz o quê:** abaixo dos cartões, a linha fixa **Orquestrar, planejar e revisar** com Claude e uma linha por
  função — Explorar o código, Escrever o código, Documentar, Massa e testes automáticos, Pesquisar na web, Segunda opinião
  na revisão — com o nome à esquerda e um seletor à direita. `Ninguém` é uma opção; provedor desligado ganha
  ` (ligar)` e escolhê-lo o liga. Escolher outro provedor roda `aidw.py providers assign <função> <provedor>`; uma ação
  de provedores por vez (o seletor mostra `…` durante ela e outros cliques são ignorados), a falha deixa o motivo em
  vermelho na linha da função e o seletor no valor real, e escolher o valor atual não chama nada. Sem `functions` na
  resposta (AiDW antigo) a seção não aparece.
- **Modelo por função:** cada linha de função ganha um segundo seletor, à direita do provedor, com `Automático` e as
  famílias do provedor efetivo na ordem recebida; o valor é `functions[].model`. Família escolhida mostra o nome, e o
  `model_id` em uso aparece embaixo da linha em letra pequena e apagada. Família escolhida fora da lista aparece com
  ` (indisponível)`. Sem famílias aparece só `Automático`; `Ninguém` não tem seletor de modelo. Escolher roda
  `aidw.py providers model <função> <família|auto> --provider <efetivo> --json` com a mesma trava e os mesmos erros do
  seletor de provedor; escolher o valor atual não chama nada. Em painel estreito os dois seletores vão para a linha de
  baixo do nome.
- **Botão de ligar/desligar** para cada provedor, menos o Claude: roda `aidw.py providers on|off <nome>`; enquanto
  roda, o botão mostra `…`, e um erro fica em vermelho embaixo do provedor. A mudança vale para todos os chats do
  Claude Code da máquina já na próxima delegação; o que está rodando termina normalmente.
- **Cotas** de cada provedor ligado: o Claude, da sessão (5h e 7d); OpenCode, Codex e Antigravity, de
  `aidw.py providers --usage --json`, as janelas do plano (`5h`, `7d`, `30d` em % usada e quando cada uma renova). O
  OpenCode mostra também os tokens de hoje e dos últimos 7 dias nesta máquina. Sem medição ou sem dado, diz por quê
  ("cota indisponível · sem dados", "não instalado", "sem login", "demorou demais para responder").
- Dados: `aidw.py providers --json` a cada 5 s enquanto o painel desenha (provedores, funções, famílias, versões e
  modelos novos) e `providers --usage --json` a cada 5 min e ao abrir ou ligar/desligar; a mesma resposta alimenta o
  hover de provedores na faixa. Ligar, desligar, atribuir, escolher modelo ou atualizar não gasta tokens.

## Geral

Uma página só, sem abas:

1. **Mapa da demanda:** o resumo (até 4 linhas) e o **progresso** nos dois grupos, com o nome da etapa atual. Quando o
   time ou a QA devolve, a etapa de fora fica amarela com "↩ voltou do Testes QA"; um contador guarda as voltas por etapa.
2. **Números:** delegações, tokens e tempo dos agentes; na revisão de PR, as PRs e os comentários publicados; no levantamento,
   as dúvidas abertas.
3. **Próximo passo:** a nota do `demand.json` (`demand set --note`), quando há.
4. **O bloco do uso:** desenvolvimento → **Critérios e regras**; levantamento → **Card × código** e **Estimativa**.

Dados: o resumo é o `demand.json` → `summary`, gravado pelo orquestrador ao entender o card; as etapas de fora são
gravadas pelo orquestrador **quando você avisa** no chat.

### Critérios e regras (desenvolvimento)

- Três seções, cada uma com a cobertura à direita ("2 de 5 com teste, 3 sem teste"): **Critérios de aceite** (`CA1…`), **Regras de negócio** (`RN1…`) e
  **Cenários** (`CN1…`), uma linha por item com o identificador, o texto e o status.
- **Status pelo nosso código e pelos nossos testes** (code review e QA não contam):
  - **Falta:** a demanda ainda não passou da implementação, ou o item não está em nenhuma entrega do plano;
  - **Sem teste** (amarelo): passou da implementação e o item está numa entrega (`Covers:` do plano);
  - **Coberto** (verde): um passo do roteiro que prova o item (coluna `Criterion`) tem ✅.
- Dados: o plano numera os itens com o texto do card e diz em cada entrega o que ela cobre (`Covers: CA1, RN2`); o
  roteiro do qa diz em cada passo o critério que ele prova. Sem plano, os critérios vêm do resumo do card, todos em
  "Falta".

### Card × código e Estimativa (levantamento)

- **Card × código:** o que o card pede; os pontos validados no código, cada um com a situação (precisa mudar, é a dor,
  não muda, nada a reaproveitar), o "hoje no código" e o "para a demanda"; e **Onde a mudança toca**.
- **Estimativa:** os números (story points do card como está, story points quebrados, dias de dev e de QA, complexidade,
  confiança), o esforço por bloco em barras de mínimo a máximo, a recomendação de quebra em itens e os **Riscos**.
  Comentar no card é pedido no chat.
- Dados: o `survey-<id>.md` no formato fixo da referência *survey*.

## Métricas

- **Resumo:** delegações, rodadas de revisão, tokens dos agentes e do orquestrador ("sem registro" sem o
  `orchestrator-metrics.md`), tempo de agentes trabalhando e o custo das delegações quando o `metrics.md` traz.
- **Falhas do DeepSeek** (só quando houve alguma): por agente e entrega, quantas seguidas, quanto falta para subir do
  High ao Max e o último erro, do `worker-runs.jsonl`.
- **Por agente:** barras de tokens; o orquestrador entra como mais uma linha, em laranja, com os turnos.
- **Orquestrador:** cache lido, cache escrito, saída, a parte dele no total da demanda e uma linha por sessão e modelo,
  do `orchestrator-metrics.md`. O custo é o equivalente em preço de API: uma régua do peso no limite do plano, não a
  conta.
- **Orquestrador por etapa:** a seção por etapa do `orchestrator-metrics.md`, da etapa mais cara para a mais barata.
- **Tokens por dia** (com dois dias ou mais) e **por modelo e effort**.
- **Resultado das chamadas e retrabalho:** etiquetas com contagem e as voltas.

## Testes e Review (Dúvidas no levantamento)

Só para consulta: os achados da revisão, o teste manual e os comentários de PR; no levantamento, as dúvidas. O número no
botão da faixa soma o que ainda espera você em cada aba: achados sem decisão que a rodada seguinte não deu como
corrigidos ou fechados, e os passos do roteiro (automáticos e manuais) que ainda não passaram (sem `Result` ou `❌`),
só nas etapas de teste (`TEST`, `TEST_ADJUST`, `MANUAL_TEST`): antes delas nada roda, depois o teste está fechado.

### Revisão (desenvolvimento)

- **Rodada** em botões, por tipo: Plano r1, Código r1, Código r2… Abre na rodada com achado a decidir; senão, na última do
  código.
- **Situação** em abas: Com você (a decidir) · Mantidos · Descartados · Todos.
- **Filtros** por severidade, categoria (qualidade, bug, segurança) e status.
- **Cada achado**, separado por um traço fino: severidade, ID, `arquivo:linha` e situação; o que foi apontado; o código **antes e
  depois** quando o achado propõe mudança; a **recomendação do AiDW**; nas dúvidas, as opções do próprio achado; e,
  depois de decidido, a decisão gravada na triagem.
- Dados: os achados no `review-*-rN.md` (categoria no título, `Before:` e `After:`, `**Recommendation:**`); a decisão
  vem do `triage-*-rN.md`, que o orquestrador grava a partir do que você disse no chat.

### Testes (desenvolvimento)

- Progresso no topo (passaram, falharam, faltam), só com os passos ativos.
- Bloco **Próximo** em destaque com o passo da vez: seção, o que fazer e o esperado. O resultado e a evidência vão no chat, com o
  orquestrador, que marca o roteiro.
- A lista pelas seções do roteiro, com a evidência de cada passo feito; a preparação fica recolhida; os passos removidos,
  escondidos.

### Comentários (revisão de PR)

- **Os comentários da triagem** (`C1`, `C2`…; referência *pr-triage*): cada um junta os achados que dizem a mesma coisa,
  agrupados **por PR**. Filtros: A decidir · Publicados · Todos.
- **Cada comentário:** severidade, id, `arquivo:linha`, situação, título, o **texto que vai para a PR** e a recomendação.
  Publicados e recusados ficam recolhidos.
- O que publicar, os ajustes de texto e se o AiDW aprova cada PR (manual, o padrão; sim; não) são decididos no chat, na
  revisão final.

### Dúvidas (levantamento)

- As abertas por tema, cada uma com para quem é, o que muda na estimativa e por que importa; as respondidas, uma linha
  cada. A resposta vai no chat; o orquestrador atualiza o levantamento.

## O que alimenta o painel

| Quem | Grava |
|---|---|
| `aidw.py demand set` | `--summary`, `--note`, `--pr <repo>=<n>`, `--extra-step` e as etapas `CODE_REVIEW` e `QA_TEST` |
| Orquestrador | o resumo ao entender o card; as etapas de fora quando você avisa; as suas decisões dos achados no `triage-*-rN.md` |
| Planner | os critérios e as regras do card numerados como `CA1`, `RN1`, e o `Covers:` de cada entrega |
| Reviewer | a categoria no título, `Before:` e `After:` e a `Recommendation:` de cada achado |
| qa | as colunas `Criterion` e `How` e o `Result` de cada passo do roteiro |
| Explorer (levantamento) | o formato do levantamento |
| `aidw.py providers` | `.aidw/providers-claude.json` (provedores de CLI ligados); as cotas são consultadas nas CLIs quando o painel desenha |
