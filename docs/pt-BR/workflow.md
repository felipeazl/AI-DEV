# O fluxo

O que acontece entre o `/aidw go 1234` e a PR aberta: as etapas, quem faz cada uma, onde você decide, como o
orquestrador escolhe o próximo passo e o que fica gravado.

## A ideia

Um chat único que faz tudo (lê o código, planeja, codifica, se revisa) acumula contexto: no fim da demanda ele carrega
centenas de linhas lidas no começo, fica mais caro a cada mensagem e erra mais. O AiDW separa os papéis sem multiplicar
etapas:

- O **orquestrador** é o chat principal. Ele lê, organiza e coordena, mas não lê código para planejar nem implementa.
  O contexto dele é o maior custo da demanda, então ele lê arquivo só quando precisa decidir algo dele.
- Cada etapa roda num **agente novo** (um subagente nativo), que recebe **arquivos por caminho** — o plano é a tarefa
  do coder —, grava o resultado na pasta da demanda e devolve um JSON com um `state`.
- **Cada agente roda uma vez por etapa.** Uma rodada nova precisa de um motivo nomeado: o seu ajuste, um achado
  mantido, um teste que falhou ou um resultado que não fez sentido.
- **Você decide** o modelo de tela (quando houver), o plano, os achados da revisão, a sua revisão de código, os passos manuais do teste e a PR; o resto
  roda sozinho.

## Etapas (`development`)

```text
Entender → Explorar → (mudança visual sem design: você escolhe 1 de 3+ modelos de tela) → Plano → Sua aprovação
        → Implementar (em paralelo: o README e as Tasks no board, o roteiro de testes e a massa)
        → Revisão → você decide os achados → Correção ⇄ Re-revisão
        → Sua revisão de código → Testes (o qa roda API e navegador; os passos manuais você roda com o orquestrador)
        → PR (commit, push e PR com um OK) → Code review e QA (fora do AiDW) → /aidw:done
```

| Etapa | Quem | Saída | Você |
|---|---|---|---|
| **Entender** | orquestrador | `summary-<id>.md`: campos do card, critérios de aceite e regras de negócio (o texto do card), decisões dos comentários (autor e data), trabalho existente, as notas da base que importam | só se já houver trabalho (Tasks, PR, branch): continuação, correção ou retrabalho? |
| **Explorar** | explorer (opcional `researcher`) | `exploration-<assunto>.md`: perguntas numeradas respondidas com `arquivo:linha`, contratos entre sistemas, ids e dados reais; `research-<assunto>.md` opcional se restar lacuna externa/documental | — |
| **Modelos de tela** (só em mudança visual sem design pronto) | orquestrador | pelo menos 3 modelos desenhados no chat (ou arquivos HTML na pasta da demanda), com prós, contras, esforço e uma recomendação; `ui-options-<id>.md` e o escolhido em `ui-<id>.html`, a referência do plano, do código, da revisão e dos testes | **sim: você escolhe, combina ou pede outra rodada** |
| **Plano** | planner | `plan-<id>.md`: spec-driven, curto e autossuficiente — premissas verificadas, comportamento atual e desejado, os `CA`/`RN` do card, as entregas `E1…` com os arquivos e o build | — |
| **Sua aprovação** | você + orquestrador | o orquestrador lê o plano e aponta o que não fecha; você aprova ou pede ajuste (planner em modo fix) | **sim: nada vai para o código sem o seu OK** |
| **Implementar** | coder (um por entrega), documenter, qa | o código no worktree; `readme-<id>.md` (no card quando o contexto anexa) e uma Task por entrega no board; `test-script-<id>.md` com a massa | as escritas da massa, de uma vez |
| **Revisão** | reviewer | `review-<id>-r<N>.md`: qualidade, bugs e segurança numa passada, cada achado com a recomendação de manter ou descartar | **sim: você decide cada achado, a cada rodada** |
| **Correção** | coder → reviewer | só os achados mantidos; a re-revisão olha só as correções | — |
| **Sua revisão de código** | você | um pedido seu vira correção e revisão só dela | **sim** |
| **Testes** | qa, depois você + orquestrador | o qa confere o roteiro contra o diff final, roda os passos automáticos e marca o resultado; os manuais você executa, um por vez | **sim, nos passos manuais** |
| **PR** | documenter, depois o orquestrador | `pr-<id>.md` (mensagem de commit, título, descrição, pendências para a QA); com o seu OK: commit, push, PR | **sim: um OK** |

Os modelos de tela são dispensados quando um design pronto (ex.: Figma) cobre a tela ou quando não há decisão de design
(um texto, um alinhamento quebrado, mais um campo no mesmo padrão); o orquestrador avisa em uma linha, e você pode
pedir os modelos mesmo assim.

Bug, melhoria, dívida técnica e correção urgente usam este workflow. Num bug, a causa-raiz é a primeira pergunta do
explorer (reproduzir ou mostrar a causa); numa dívida sem mudança de comportamento, o plano diz isso e o roteiro cobre a
regressão. O contexto pode acrescentar etapas de fora (ex.: uma validação de UX antes da PR,
[contexts.md](contexts.md#etapas-de-fora)).

## Como o próximo passo é escolhido

Cada agente termina com `"state": "<chave>"`, e o `[rules]` do `orchestrator/config/routing.toml` dá a próxima ação
(`plan_ready` → `PLAN_APPROVAL`, `review_findings` → `TRIAGE`, `tests_passed` → `PR`, `agent_wrote` →
`HUMAN_APPROVAL`…). O orquestrador aplica a regra;
os agentes não escolhem o próximo passo. Um `state` ausente ou desconhecido é falha: o orquestrador pede de novo só o
JSON. O contexto pode sobrepor regras em `contexts/<nome>/routing.toml`.

Não há limite de rodadas: um laço (explorar ⇄ planejar, revisar ⇄ corrigir) roda até a etapa terminar, e cada rodada
nova precisa de um motivo nomeado.

## Agentes e effort

Cada etapa é roteada dinamicamente por delegação com o `aidw.py route`: níveis de complexidade (`light | standard | complex`)
calculados a partir dos sinais `Complexity:` da entrega (`files`, `systems`, `signals` no `plan-<id>.md`), pisos
opcionais, perfil `[execution]` local, revisão entre provedores e régua de famílias (`config/models.toml`). São apenas 7
agentes base, sem cópias de variantes; cada decisão vai para `<demanda>/routes.json`, e o `metrics.md` grava `Level` e
`Signals` (`aidw.py route --report` consolida entre demandas). Workers do T3 começam em DeepSeek Flash High e sobem
para Max depois de 2 falhas seguidas do papel na mesma entrega (`route`); quando o catálogo não oferece Max, ficam em
High com aviso. Veja [agents.md](agents.md#modelos-e-roteamento).

## Revisão e triagem

O reviewer revisa cada entrega contra o plano numa passada: os padrões do time, **bugs** (cada um com o cenário de
falha rastreado no código) e **segurança** (cada falha com o caminho de ataque). Quando o contexto tem um checklist de revisão, ele roda só os
itens cujo gatilho aparece no diff. Cada achado tem ID, severidade, categoria, a correção mínima dentro do escopo, o
código antes e depois e a recomendação (manter ou descartar, e por quê). Dúvidas de regra ou de arquitetura vêm como dúvida, não como achado.

Os achados vão para **você** a cada rodada, e você decide no chat. Antes de recomendar descartar um achado crítico ou
importante, o orquestrador confere a premissa (skill `verify-premise`). As decisões ficam em `triage-<id>-r<N>.md`; os
mantidos vão para o coder, e um reviewer novo confere só as correções. Sem nada a decidir, a demanda vai para a sua
revisão de código. Com `[review] auto_triage = "suggestions"`, uma `SUGESTAO` em que revisor e orquestrador concordam é
decidida sem perguntar, gravada como `Decided by: auto` e listada na sua revisão para você reverter
([configuration.md](configuration.md#review-auto_triage)).

## Testes

- **Roteiro e massa, em paralelo com o código:** logo depois da sua aprovação do plano, o qa escreve
  `test-script-<id>.md` — cada `CA`/`RN` com passos, resultado esperado, evidência e como provar (`auto-api`,
  `auto-browser`, `auto-suite` ou `manual`) — e levanta a massa: acha os registros que já existem e lista em
  *Approvals* o que precisa ser criado ou alterado. Você aprova os blocos de escrita de uma vez, enquanto o código é
  escrito.
- **Depois da sua revisão:** o qa confere o roteiro contra o diff final, roda as escritas aprovadas, os passos
  automáticos (API e navegador — Playwright ou Chrome DevTools primeiro; Claude in Chrome, o seu Chrome logado, só quando nenhum dos dois funciona) e a regressão da área, e escreve
  ✅/❌ e a evidência no roteiro.
- **Passos manuais** (aplicativos desktop, hardware, um julgamento visual): o orquestrador mostra um passo por vez,
  você executa e manda a evidência no chat, e ele marca o resultado. O orquestrador nunca usa o navegador: um passo que
  o qa deixou manual só porque nenhum navegador conectou volta para um qa novo assim que você o conecta.
- **Ajustes de teste:** mudança de código só para testar (bypass, flag, mock) é feita pelo coder, marcada com
  `AIDW-TEST`, num patch separado (`test-env-<id>.patch`); sai antes do commit, e um hook recusa o commit que ainda tem
  a marca.
- Falhou → correção, revisão só dela e reteste só dos passos afetados.

## PR

O documenter escreve `pr-<id>.md`: a mensagem de commit, o título e a descrição da PR em linguagem simples, os work
items ligados e as pendências para a QA. O orquestrador confere que os ajustes de teste saíram, te mostra tudo com os
comandos exatos e, com **um OK**, faz o commit, o push e abre a PR (pela skill do contexto, quando ele tem uma). A partir
daí a demanda está com o time (`CODE_REVIEW`) e depois com a QA (`QA_TEST`); você avisa o orquestrador quando ela muda.

**Depois da entrega** (um bug devolvido pela QA, um pedido de mudança na PR, um ajuste pequeno): o caminho curto
(`/aidw fix`), sem plano novo — o resumo do item, o explorer quando o item ainda não aponta a causa, o coder, a revisão
só da correção (os achados vão para você), o reteste dos passos afetados e uma linha em *Addenda* no fim do plano. O
`demand set <id> --loop bug-<n>` numera as rodadas de revisão desse laço a partir de 1. Um bug devolvido pela QA ou um
pedido de mudança da revisão do time é um **escape**: o reviewer também diz se o diff original já mostrava o problema
e, se sim, redige um *candidato ao checklist* que o `/aidw:done` te oferece.

## Revisar a PR de outra pessoa (`pr-review`)

O orquestrador revisa a PR que outra pessoa abriu, sem plano nem correção: quem corrige é o autor, você escolhe o que é
publicado.

```text
/aidw go us-1234 pr 5678 5679      ← o card e as PRs (podem ser de repositórios diferentes)
```

1. **Entender:** `summary-<id>.md` com o card e, por PR, autor, descrição, destino, itens ligados e o que já foi
   comentado.
2. **Worktree da PR:** `aidw.py worktree create --repo <repo> --demand <id> --pr <n>` busca a PR já mesclada no
   destino, cria um worktree só leitura e grava `diff-pr<n>-<repo>.patch`. O orquestrador roda o build nele.
3. **Revisão:** um reviewer no modo PR (qualidade, bugs e segurança), com todas as PRs da demanda; cada achado vem com o
   rascunho do comentário.
4. **Revisão final:** por PR, os comentários propostos. Você escolhe o que publicar, ajusta o texto e responde "Aprovar
   a PR?": **manual** (o padrão: você aprova na ferramenta), **sim** (o AiDW aprova) ou **não**. Publicar e aprovar são
   ações travadas. O estado do card nunca muda.
5. **O autor atualizou a PR:** o mesmo `worktree create --pr <n>` grava o diff só do que mudou, e um reviewer novo
   confere com os mesmos IDs.

## Levantamento (`survey`)

Entender e estimar um card **antes** de implementar. Só leitura: sem worktree, plano nem código.

```text
/aidw survey 1234                  ← o card (id ou link)
/aidw survey "<texto da demanda>"  ← sem card: a demanda é survey-<slug>
```

O orquestrador numera o que o card pede em `points-<id>.md`; o explorer, na exceção do levantamento (Sonnet high),
confirma cada ponto no código e mapeia o fluxo de ponta a ponta; o orquestrador estima pela régua da referência
*survey* e grava `survey-<id>.md` com horas, story points, complexidade, confiança, riscos e as dúvidas. O comentário no
card só sai com o seu OK. Se o card for implementado depois (`/aidw go <id>`), o fluxo começa no `EXPLORE`,
reaproveitando o levantamento.

O `/aidw survey` carrega um orquestrador enxuto (`orchestrator/SURVEY.md`): só o explorer, sem os workflows de
desenvolvimento, com o procedimento e a régua já dentro, para cada turno do orquestrador reler um contexto menor.

## Correção, pergunta, investigação, card e revisão da base

Comandos para o que não é uma demanda nova a implementar. Todos menos o `fix` carregam um orquestrador enxuto
(`orchestrator/<MODO>.md`, como o do levantamento): só os agentes que o modo usa, sem os workflows de desenvolvimento.
As demandas deles vão `UNDERSTAND` → `EXPLORE` → `ANSWER` e ficam em `ANSWER` enquanto você lê, pergunta mais ou
decide; o `/aidw:done` fecha.

| Comando | Demanda | Agentes | Resultado |
|---|---|---|---|
| `/aidw fix us-1234 bug 5678` | a que já existe | o fluxo completo, pelo caminho curto | a correção, a revisão só da correção e o reteste dos passos afetados; sem plano nem Task nova |
| `/aidw ask <pergunta>` | `ask-<slug>` | explorer | `answer-<id>.md`: a resposta curta e a evidência (`arquivo:linha`, consulta); uma nota da base pode responder sem delegar |
| `/aidw investigate <evidência>` | `inv-<slug>` (ou `bug-<n>`) | explorer, documenter | `investigation-<id>.md`: a causa provada (ou a próxima hipótese), o impacto e as opções; depois você escolhe: Bug, dívida técnica, corrigir agora ou nada |
| `/aidw card <ideia>` | `card-<slug>` | explorer (quando o texto afirma algo do código), documenter | `workitem-<id>.md`: o rascunho e os campos; criado no board só com o seu OK |
| `/aidw kb-review [escopo]` | `kb-review-<data>` | explorer | `kb-review-<id>.md`: por nota, o que vale, o que mudou e o que sumiu; as notas mudam com o seu OK, depois `kb index` e `kb check` |
| `/aidw refine <cards ou sprint> [profundo]` | `ref-<card ou slug>` | explorer (padrão; a exceção do mapa do fluxo em `profundo`) | `refine-<card>.md` por card — em uma frase, prontidão, card × código, onde toca, riscos e as dúvidas por quem responde — e `refine-<id>.md`, o índice do lote; sem estimativa |
| `/aidw explain <card(s) ou fluxo> [leve]` | `exp-<card ou slug>` | explorer (a exceção do mapa do fluxo; o padrão em `leve`) | `explain-<tema>.md`: o contexto, o fluxo de ponta a ponta, as regras de negócio, o estado do trabalho, *Para assumir*, um glossário e as dúvidas |

Só leitura em código e ambientes; uma escrita que qualquer um deles precisasse volta como proposta, como dizem as
policies.

## Quando você é chamado

1. **Pontos fixos:** a aprovação do plano, os achados de cada rodada de revisão, a sua revisão de código, os passos
   manuais do teste e o OK da PR.
2. **Ações travadas:** SQL de escrita, chamada de API que muda estado, e-mail/OTP — o agente propõe, o orquestrador
   junta e pede o seu OK.
3. **Dúvida real ou mais de um caminho válido:** uma pergunta, com opções, a recomendação e o porquê.
4. **Algo fora do plano:** escopo maior, ambiente bloqueado.

## O que fica gravado

Tudo da demanda fica em `<pasta de estado>/<id>/`:

| Arquivo | Conteúdo |
|---|---|
| `demand.json` | etapa, status (`active`/`paused`/`done`/`dropped`), resumo, repositórios, Tasks, PRs, laço, histórico das etapas |
| `interruption.json` | última interrupção por cota, cobrança ou erro do servidor, gravada pelo hook `StopFailure` e apagada no próximo `demand set` |
| `summary-<id>.md` | o card resumido, para nenhum agente reler o card |
| `exploration-<assunto>.md` | as respostas do explorer, reusadas pelo plano |
| `research-<assunto>.md` | pesquisa com fontes (docs internas/oficiais, GitHub, web) quando o explorer deixou lacunas abaixo de confiança alta |
| `plan-<id>.md` (e `plan-<id>-v<N>.md`) | o plano versionado: a fonte da verdade e a tarefa do coder |
| `task-<agente>-<assunto>.md` | só quando há algo que não está em outro arquivo: as perguntas do explorer, os ajustes do plano, os achados mantidos |
| `diff-<id>-<E>-r<N>.patch` · `review-<id>-r<N>.md` · `triage-<id>-r<N>.md` | cada rodada da revisão, com as suas decisões |
| `test-script-<id>.md` · `qa-<id>-r<N>.md` | o roteiro com a massa e o resultado de cada passo, e o relatório do qa |
| `test-env-<id>.patch` · `test-env-<id>.md` | os ajustes temporários de teste |
| `pr-<id>.md` | commit, PR e pendências para a QA |
| `learnings-<id>.md` | o que nasceu no chat e vale para as próximas demandas |
| `metrics.md` · `orchestrator-metrics.md` | uma linha por delegação (agente, modelo, effort, tokens, ferramentas, duração) e o consumo do chat principal |
| `delivery-usage.jsonl` · `delivery-metrics.md` | o uso de cada execução por entrega e o custo por entrega aceita |

Os nomes de arquivo são sempre em inglês; o conteúdo segue o idioma do contexto
([configuration.md](configuration.md#idioma)). Demandas criadas antes da troca para o inglês (`resumo-`,
`plano-`, `metricas.md`…) são renomeadas uma vez pelo `python aidw.py migrate --apply`; os nomes antigos não são mais lidos.

### Métricas

Depois de cada subagente, a linha vai para o `metrics.md` pelo `aidw.py record`, com os números reais. No Claude Code o
plugin `aidw-mods` roda o `record` sozinho e soma o consumo do chat principal no `orchestrator-metrics.md`
([mods.md](mods.md)); sem ele, e no Codex, o orquestrador roda o `record`. Os números **nunca são estimados**. Quando o
usuário aprova uma entrega, `record --accepted --delivery E1` grava os totais em `delivery-metrics.md` (execuções,
correções, falhas, tempo, tokens e custo); o custo do chat aparece abaixo, sem ser dividido por entrega.

### Retomar

`/aidw exit` grava a etapa e o próximo passo (`paused`). Depois, `/aidw go` sem argumento no worktree ou no repositório
acha a demanda e continua da etapa gravada; `python aidw.py open --demand <id>` faz o mesmo pelo terminal. Em esperas
longas (o review do time, a QA), feche o chat e retome num novo: a pasta da demanda tem tudo.

No Claude Code, o hook `StopFailure` grava `interruption.json` na pasta da demanda quando a sessão é cortada por cota,
cobrança ou erro do servidor (hora, sessão, provedor, erro e etapa; nunca o detalhe do erro nem a última mensagem); o
próximo `demand set` apaga o arquivo. Na retomada, o `demand show` traz `interruption`, os becos sem saída
(`--dead-end`) e as dúvidas abertas (`--open-question`, fechadas com `--answered`): o orquestrador diz em uma linha que
a sessão anterior foi cortada e por quê, lê essas listas e não refaz um beco sem saída sem um fato novo
([demands-and-worktrees.md](demands-and-worktrees.md#estado-da-demanda)). O hook `PreCompact` manda o resumo da
compactação preservar o id e a pasta da demanda, a etapa, as suas decisões, os becos sem saída, as dúvidas abertas e as
delegações em andamento (até 1.500 caracteres).

### Concluir

`/aidw:done` fecha a tarefa: parte do `aidw.py kb collect <id>`, grava no contexto só o que foi **verificado** e vale
para as próximas demandas, pergunta uma vez sobre os candidatos ao checklist, se houver, valida, reinstala e faz
commit e push **só do repositório do contexto**.

## A base de conhecimento no fluxo

Quando o contexto tem uma base de conhecimento ([contexts.md](contexts.md#base-de-conhecimento)):

- **No começo**, o orquestrador roda `kb search` com os termos do card e lista no `summary-<id>.md` os **caminhos** das
  notas que importam; toda tarefa leva esses caminhos, e os agentes leem as notas antes do código.
- **Durante**, cada agente anota o que aprendeu no próprio relatório (seção *Knowledge base*). O `learnings-<id>.md`
  fica só para o que nasce no chat: as suas decisões, as do negócio, os bloqueios de ambiente que o orquestrador
  resolveu.
- **No fim**, o `/aidw:done` roda `kb collect <id>` (junta tudo no `collect-<id>.md`), atualiza a base e faz o commit do
  contexto.
