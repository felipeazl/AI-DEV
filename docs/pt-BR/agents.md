# Agentes

Um agente é um **papel** com uma definição (`agents/<papel>/AGENT.md`), ferramentas e skills. O orquestrador é o chat
principal; os outros são **7 agentes delegados base** (`explorer`, `researcher`, `planner`, `coder`, `reviewer`, `qa`,
`documenter`),
executados como subagente nativo do provedor do chat (`Agent` no Claude, `spawn_agent` no Codex, subagente no Gemini) ou
entre provedores pelo T3 Code (`delegate_task`) ou `aidw.py delegate --provider`. Não há cópias de variantes.

São oito papéis ao todo: orchestrator, explorer, researcher, planner, coder, reviewer, qa e documenter.

## Papel e nome

O **papel** é fixo e é o que o AiDW usa internamente (`coder`, `reviewer`…). O **nome** é o que aparece para você e
pode ser trocado no `aidw.config.toml` (por padrão é igual ao papel). No Claude Code os 7 agentes se chamam
`aidw:<nome>`; no Codex, `aidw-<nome>`; no Antigravity, `aidw-<nome>`.

| Papel | Ferramentas | Escreve código? |
|---|---|---|
| `orchestrator` | as do chat | não (só quando você pede, ou na manutenção do próprio AiDW) |
| `explorer` | leitura, shell (SELECT pelo validador do contexto), grava o relatório | não |
| `researcher` | leitura, busca/leitura web (`WebSearch`, `WebFetch`), `Context7`, grava o relatório | não |
| `planner` | leitura, shell, grava o plano | não |
| `coder` | leitura, edição, shell | **sim**, só no worktree |
| `reviewer` | leitura, shell, grava a revisão | não |
| `qa` | leitura, shell, navegador (Playwright, Chrome DevTools; Claude in Chrome de reserva), grava o roteiro e o relatório | não (pede ajustes ao coder) |
| `documenter` | leitura, edição, shell, board | só texto (Tasks, PR) |

Cada papel recebe também os servidores MCP que o `config/mcp.toml` libera para ele, menos as ferramentas que o contexto
bloqueia para ele (`disallowed_tools`).

## O que cada um faz

**Orchestrator** — conduz a demanda de ponta a ponta: entende o card, encomenda a exploração e o plano, **lê o plano** e
o leva à sua aprovação, dispara em paralelo o código, as Tasks e o roteiro de testes, leva os achados da revisão a você,
roda os passos manuais do teste com você e, com o seu OK, faz o commit, o push e abre a PR. Ele nunca lê código nem
usa o navegador: achar uma causa é trabalho do explorer, e o navegador é do qa.

**Explorer** — o leitor barato. Recebe perguntas numeradas ("onde fica a validação?", "qual o contrato do endpoint
X?") e responde com `arquivo:linha` ou com a consulta que prova: ids, enums, dado real pelo validador de SELECT do
contexto, chamada de API que só lê. Não desenha a solução nem altera nada. O relatório `exploration-<assunto>.md` é
reusado pelo plano. No **modo levantamento**, valida cada ponto do card e mapeia o fluxo de ponta a ponta. É também o agente por trás do
`/aidw ask`, `/aidw investigate`, `/aidw card`, `/aidw kb-review`, `/aidw refine` e `/aidw explain`.

**Researcher** — auxiliar opcional do explorer. Acionado só quando o código, as leituras de ambiente e a base de
conhecimento deixam lacunas abaixo de confiança alta (APIs externas, versões de bibliotecas/frameworks, comportamento de
runtime/SO, padrões/RFCs ou docs internas fora do repositório explorado). Pesquisa documentação interna, `Context7`,
sites oficiais, repositórios e issues no GitHub, artigos técnicos e vídeos (sem vazar segredos nem nomes privados de
contexto na busca externa), gravando `research-<assunto>.md` com fontes citadas. Nunca entra por padrão quando o explorer
já tem confiança alta.

**Planner** — escreve o `plan-<id>.md` (skill `to-spec`, pré-carregada): um plano **spec-driven, curto e
autossuficiente** — premissas verificadas, comportamento atual e desejado, os critérios de aceite e as regras de negócio
do card (`CA1`, `RN1`) e as **entregas** `E1`, `E2`… Cada entrega é o que um coder termina numa passada: os arquivos e o
que muda em cada um, os critérios que cobre, os testes de código que precisa, a doc do repositório que fica
desatualizada, o build e o `Verify` do sistema quando ele declara um. Quando a tarefa cita `PRODUCT.md`, `DESIGN.md` ou
`SECURITY.md`, lê esses arquivos antes de desenhar; o plano aponta a linha que limita a solução
([contexts.md](contexts.md#modelos-do-produto-do-desenho-e-da-segurança)). No **modo fix**, aplica os ajustes que você pediu. Se precisa de código que não conhece,
devolve `plan_needs_exploration`.
Premissa que ele não conseguiu confirmar e que pode mudar o que o usuário consegue fazer (um limite, um valor de
configuração) vira pergunta para você antes da aprovação, com o efeito se o valor real for menor e se for maior.

**Coder** — implementa **uma entrega por vez** no worktree, segue as convenções do projeto, roda só os comandos de build
e teste do plano, revisa o próprio diff e grava o patch. Num bloqueio de ambiente, reporta o comando e o erro exatos e
para. Nunca faz commit: o trabalho fica no worktree até a etapa PR. Testes de código só onde o ponta a ponta não
enxerga (um cálculo, um mapeamento, uma transição de estado…). Quando o sistema declara `Verify`, roda esse comando
depois do build e dos testes, antes de entregar; se falhar, corrige o código e nunca enfraquece a referência com que ele
compara (referência errada → `implementation_has_open_questions`). O resultado vai em `validation.verify` (`passed`,
`failed` ou `skipped`, com o motivo em `notes`; `failed` não é aceito como pronto)
([contexts.md](contexts.md#sistemas)). **Ajuste de teste** (a pedido do qa): mudança temporária
marcada com `AIDW-TEST`, num patch só; a revisão e o commit nunca o veem.

**Reviewer** — revisa o **diff** de cada entrega contra o plano numa passada (skill `code-review`, pré-carregada):
qualidade (o guia do time e as convenções do repositório), **bugs** (cada um com o cenário de falha) e **segurança**
(cada falha com o caminho de ataque). Cada achado tem ID estável, severidade, categoria, a correção mínima, o código antes
e depois e a **recomendação** (manter ou descartar, e por quê). Quando o contexto tem um checklist de revisão, roda só
os itens cujo gatilho aparece no diff. A tarefa traz o resultado de `validation.verify`; mudança na referência que o
`Verify` compara (resposta gravada, contrato, arquivo esperado) é ponto de atenção, e `skipped` sem motivo aceitável
vira achado. Com `SECURITY.md`, ele é o modelo de ameaça: achado de segurança `CRITICO` cita a linha `S<n>` que o torna
real, o que o modelo diz não ser ameaça nunca é `CRITICO`, e sem modelo o achado diz `no threat model`. Ao revisar a correção de um **escape** (um bug devolvido pela QA, um pedido de
mudança da revisão do time), também redige um *candidato ao checklist* para o `/aidw:done`. No **modo PR** (a PR de outra pessoa), cada achado que
vale contar ao autor vem com o rascunho do comentário; ele nunca comenta, aprova nem conclui a PR.

**QA** — o chat define os critérios, planeja os testes e conduz os passos manuais com você, coletando evidências. No
T3 Code, `--role qa` usa `--qa-task plan` por padrão; `plan` e `manual` ficam no chat. Com o OpenCode ligado (T3 ou
Claude Code), o DeepSeek só busca massas de teste autorizadas (`--qa-task data`) e executa verificações automáticas de
backend/web (`--qa-task automated`); `plan` e `manual` ficam no chat.

**Documenter** — depois da aprovação do plano, escreve o README da demanda (`readme-<id>.md`: o que o card entrega, em
palavras simples, sem o detalhe técnico do plano nem as suas decisões), anexa ao card quando o contexto pede e cria uma Task por
entrega; o
plano fica na pasta da demanda como a spec dos agentes. Depois dos testes, atualiza o README com o que foi feito e
testado e escreve o `pr-<id>.md` (mensagem de commit, título, descrição, work items, pendências para a QA). Quem faz o
commit, o push, abre a PR e troca o README no card é o orquestrador, com o seu OK. No modo **work item**
(`/aidw investigate`, `/aidw card`), redige uma User Story ou dívida técnica, criada só com o seu OK dos campos.

## Modelos e roteamento

No T3, o chat planeja, revisa, define o roteiro de QA e acompanha os testes manuais. Busca, pesquisa, documentação, implementação, massas e testes automáticos usam DeepSeek Flash pelo OpenCode Go em `variant=high`; depois de 2 falhas seguidas do papel na mesma entrega, o `route` sobe para `variant=max` quando o catálogo oferece (senão fica em High com aviso). Sem essa capacidade, a delegação para. No Codex e Antigravity, o chat do host planeja e revisa. Por complexidade crescente, o Codex usa Luna, Terra e Sol para implementar. O Antigravity usa Helium em medium ou high.

No Claude Code, o chat sempre orquestra. Com o OpenCode ligado, ele também planeja e revisa, e os provedores ligados no Claude Code assumem os papéis: o **OpenCode** roda o explorer, o coder, o documenter e a massa de testes e os testes automáticos do QA (DeepSeek Flash High; Max depois de 2 falhas seguidas do papel na mesma entrega). Cada entrega aceita tem o uso e o custo em `delivery-metrics.md` (`record --accepted --delivery E1`). O **Codex** dá a segunda opinião do revisor em entregas de nível padrão e complexo (uma vez por entrega, na 1ª rodada, só leitura, em paralelo com a revisão); e o **Antigravity** faz a pesquisa na web do pesquisador (só leitura). Com o OpenCode desligado, o plano, a revisão e os demais papéis vão para os agentes nativos do Claude; o pesquisador também, num modelo Claude mais barato, se o Antigravity estiver desligado. Com o OpenCode ligado, o orquestrador usa quantos agentes o trabalho pedir (exploradores em paralelo, um Dev por worktree). Ele só divide uma entrega entre vários Devs (quantos forem as partes independentes, cada um no próprio worktree) quando ela é larga e solta, com muitas mudanças em arquivos diferentes que não dependem umas das outras; mudança amarrada fica com um Dev só. Ele lê todo diff ele mesmo e só dá a demanda por concluída quando cada critério tem evidência. Veja [commands.md](commands.md#provedores-no-claude-code).

Nos hosts nativos, vale a matriz abaixo com o provedor do chat. No Claude, a trava do `aidw-mods` confere o `routes.json` e recusa um `model` que você não pediu.

| Papel | `light` (Leve) | `standard` (Padrão) | `complex` (Complexa) | Piso |
|---|---|---|---|---|
| `orchestrator` | modelo e effort do chat (nunca sobrescritos) | — | — | — |
| `explorer` | `fast` · medium | `fast` · medium | `mid` · high | — |
| `researcher` | `fast` · medium | `mid` · medium | `top` · high | — |
| `planner` | `mid` · high | `mid` · high | `top` · high | `mid` · high |
| `coder` | `mid` · medium | `mid` · high | `top` · medium | — |
| `reviewer` | `mid` · high | `mid` · high | `top` · high | `mid` · high (r1) |
| `reviewer` (fix / trivial) | `mid` · low | `mid` · medium | `mid` · medium | — |
| `qa` | `mid` · medium | `mid` · medium | `mid` · high | — |
| `documenter` | `fast` · medium | `fast` · medium | `fast` · medium | — |

## Contrato de saída

Todo agente termina com **um** bloco JSON:

```json
{
  "state": "<um dos estados do agente>",
  "files_changed": [],
  "commands": ["<comandos exatos que rodou>"],
  "errors": [],
  "questions": [],
  "approvals": [],
  "notes": []
}
```

O `state` decide o próximo passo ([workflow.md](workflow.md#como-o-próximo-passo-é-escolhido)). `questions`: o que
bloqueia, com opções. `approvals`: ações travadas propostas (comando ou texto exato) para o orquestrador pedir o seu OK.

| Agente | Estados |
|---|---|
| explorer | `exploration_complete`, `environment_blocked` |
| researcher | `research_complete`, `environment_blocked` |
| planner | `plan_ready`, `plan_has_open_questions`, `plan_needs_exploration` |
| coder | `implementation_complete`, `implementation_failed`, `environment_blocked`, `implementation_has_open_questions`, `policy_requires_approval` |
| reviewer | `review_findings`, `review_approved`, `pr_review_done` (modo PR), `agent_wrote` (se um revisor só-leitura de outro provedor alterou algum arquivo) |
| qa | `test_plan_ready`, `test_plan_has_open_questions` (plan); `tests_passed`, `tests_failed`, `manual_test_required`, `test_adjustment_needed`, `environment_blocked`, `policy_requires_approval` (test) |
| documenter | `task_complete`, `pr_ready`, `environment_blocked`, `policy_requires_approval` |

## O que um agente recebe

O `install` monta a definição de cada agente em camadas:

1. `agents/<papel>/AGENT.md` do núcleo: ROLE, INPUT, PROCESS, OUTPUT e RULES.
2. As políticas do núcleo (`orchestrator/policies/`) e as do contexto (`contexts/<nome>/policies/`).
3. O que o contexto inclui para o papel (`[agents.<papel>] include`).
4. A lista de referências do papel (`reference`), com o momento de ler cada uma; o conteúdo **não** entra no prompt.
5. Os *Systems* do contexto: repositórios, stack, comandos de build e teste.
6. As skills do papel (núcleo e contexto); as de `preload` já vêm carregadas.
7. A regra de idioma: os relatórios saem no idioma do contexto.

Cada agente começa sem histórico. Para implementar, o orquestrador identifica uma entrega aprovada, os IDs de CA/RN,
o worktree, a revisão base e os caminhos do plano e da saída. O plano define interfaces, decisões, limites, comandos
e resultados esperados. Entregas dependentes ou que alteram os mesmos arquivos seguem em sequência.

Se o código contradiz o plano, o agente retorna `implementation_has_open_questions` com a evidência e a dúvida.
O campo `covers` contém só os critérios implementados. Em `notes`, o agente relaciona cada critério às mudanças,
aos testes e às verificações pendentes. Um teste manual aguarda a evidência do usuário.

Nas tarefas da CLI OpenCode, quando todos os sistemas relevantes forem conhecidos, comece o arquivo da tarefa com
`AiDW-Systems: id1, id2`, usando os IDs reais do contexto. A seção detalhada inclui esses sistemas e suas dependências
transitivas. Na dúvida, omita a linha. O índice resumido e as permissões continuam iguais. Mantenha a ordem objetiva e
informe o caminho do patch quando ele for necessário.

Nas tarefas da CLI OpenCode, as linhas consecutivas de metadados no início também aceitam
`AiDW-MCP: context7, playwright`. Use os IDs reais dos servidores autorizados para o papel e inclua todos os
servidores exigidos pela tarefa ou pelas políticas. Use `AiDW-MCP: none` para uma tarefa autocontida que não precise
de MCP. Na dúvida, omita a linha para manter os servidores disponíveis ao papel. Uma seleção malformada, duplicada
ou não autorizada deixa a execução sem servidores. As referências continuam disponíveis para leitura conforme a
necessidade. Um retorno rejeitado pela validação do contrato precisa ser corrigido antes do aceite.
No Claude CLI headless, `AiDW-MCP: none` explícito desativa o carregamento dos MCPs por
`--strict-mcp-config`. Listas de servidores não alteram o carregamento no Claude CLI. O chat nativo Claude continua
inalterado.

## Ligar e desligar agentes

```toml
[agents.qa]
enabled = false           # o orquestrador nunca delega a ele e faz a etapa ele mesmo, barato, ou pula
```

Com o explorer ou o planner desligados, o orquestrador faz a etapa ele mesmo. O orquestrador não pode ser desligado. Uma
config antiga com `[agents.api-db]`, `[agents.bug-hunter]` ou `[agents.security]` (papéis que saíram) é aceita com
aviso. Nomes que colidem com agentes do CLI (`plan`, `explore`, `default`, `general-purpose`…) são recusados.

## Criar um agente

1. `agents/<papel>/AGENT.md` com frontmatter `tools` e `description`, e as seções ROLE, INPUT, PROCESS, OUTPUT (com os
   valores de `state`) e RULES.
2. Os estados novos em `[rules]` do `orchestrator/config/routing.toml`.
3. O papel em `DEFAULT_AGENTS`, `DEFAULT_NAMES`, `DELEGATED_ROLES` e `RUN_PROFILE` no `aidw.py`.
4. A matriz de complexidade em `[routing.matrix.<papel>]` no `orchestrator/config/routing.toml`.
5. `[agents.<papel>]` no `aidw.config.example.toml` e, se fizer sentido, os MCPs no `config/mcp.toml`.
6. `python tests/run.py` e `python aidw.py install`.
