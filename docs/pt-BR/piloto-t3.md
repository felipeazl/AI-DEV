# Piloto: AiDW com vários provedores no T3 Code

Rascunho de desenho (2026-12-17). Objetivo: dentro do T3 Code, cada papel do AiDW pode rodar no provedor que fizer mais
sentido, por exemplo Claude orquestrando, planejando e desenvolvendo e Gemini ou Codex revisando. Fora do T3 tudo
continua como hoje: o modelo **full Claude** segue sendo o padrão.

## A ideia em uma frase

O T3 vira uma **camada opcional sobre a delegação `native`**, ligada pelo host e não pela instalação. O AiDW continua
sendo a fonte do fluxo, das policies, das skills, do plano SDD, do `routing.toml` e da KB. A camada muda só **quem
executa** um papel. Quando o host não é o T3, ou quando o provedor da rota não está disponível, o papel volta para o
subagente Claude de hoje.

## Princípios

1. **Um só jeito de ser agente.** O agente de outro provedor recebe a mesma definição que o Claude recebe:
   `.aidw/agents/<nome>.md`, que o `apply` já gera para todo provedor (`aidw.py:2350`). Ele também recebe a mesma task
   por arquivo, as mesmas skills (`SKILL.md` lidas pelo caminho) e o mesmo JSON final com `state`. O plano SDD, o
   `routing.toml` e a triagem não mudam.
2. **Fallback sempre Claude.** Uma rota que não roda (fora do T3, provedor sem login, modelo fora do catálogo, falha
   do agente) cai no `subagent_type` da tabela *Agents and effort* de hoje.
3. **Nada de modo novo.** O `[delegation] mode` continua `native` (`DELEGATION_MODES` em `aidw.py:224`): o T3 é uma
   sobreposição, não um terceiro modo. O `CLAUDE.md` gerado traz a seção de hoje e uma subseção *In T3 Code*.
4. **Garantia determinística onde o prompt não basta.** O papel só leitura de outro provedor não tem os hooks do
   Claude: uma guarda no `aidw.py` confere se o worktree mudou (abaixo).

## Os papéis: preferência relativa ao chat (2026-12-17)

O **chat principal é sempre o orquestrador**, seja qual for o modelo dele. Cada papel tem uma lista de preferência; o
primeiro provedor **disponível nesta sessão** ganha. `chat` é o provedor do chat principal.

| Papel | Preferência | Chat = Claude (Claude Code ou T3) | Chat = Codex/outro, no T3 | Chat = Codex, fora do T3 |
|---|---|---|---|---|
| Orquestrador | o chat | Claude | o chat | Codex |
| `plano` | `chat` | Claude | o chat | Codex |
| `dev` | `claude` → `chat` | Claude | **Claude** (pelo T3) | Codex |
| `revisao` | `gemini` → `codex` → `claude` → `chat` | Gemini no T3; Claude fora dele | Gemini → Codex → Claude | Codex |
| `busca`, `qa`, `docs` | `claude` → `chat` | Claude | **Claude** (pelo T3) | Codex |

Consequências:

- **Full Claude e full Codex viram casos particulares da mesma regra.** No Claude Code fora do T3, o único provedor
  disponível é o Claude, então toda lista termina nele, que é exatamente o AiDW de hoje. No Codex fora do T3, toda
  lista termina no `chat`. O `[provider] name` da instalação deixa de existir: o provedor é o do chat, detectado.
- **O modelo dentro do provedor sai do tier do papel**, como o `routing.toml:55` já faz (opus → top, sonnet → mid,
  haiku → fast). O `dev` continua *mid* com effort high, seja Claude Sonnet, seja o *mid* do Codex. O `models.toml`
  ganha os tiers do Gemini e do OpenCode.
- **Mesmo provedor do chat → subagente nativo** (`Agent` no Claude, `spawn_agent` no Codex), com as permissões fixas
  de hoje. **Outro provedor → `delegate_task` do T3**, com a guarda do item 4. Fora do T3 não há outro provedor.
- OpenCode entra na lista quando a assinatura e a questão de dados estiverem resolvidas (por exemplo
  `busca = ["opencode", "claude", "chat"]`). Até lá, Busca, QA e Docs ficam no Claude.

## 1. Detectar o host

Observado nesta sessão (2026-12-17, Claude dentro do T3 Code):

| Variável | Valor |
|---|---|
| `CLAUDE_CODE_ENTRYPOINT` | `t3-code` |
| `T3CODE_THREAD_ID` | id da thread do T3 |
| `T3CODE_CLI_PATH` | caminho do `t3.cmd` |
| `CLAUDECODE` | `1` |

Novo comando `python aidw.py host`, que imprime uma linha JSON:

```json
{"host": "t3-code", "provider": "claude", "thread": "<id>"}
```

Regra: com `T3CODE_THREAD_ID` presente ou `CLAUDE_CODE_ENTRYPOINT=t3-code` → `t3-code`. Com `CLAUDECODE=1` e sem o
T3 → `claude-code`, com o `entrypoint` (CLI, desktop…) no campo `surface`. No Codex → `codex`.
**A verificar:** o valor de `CLAUDE_CODE_ENTRYPOINT` no Claude desktop e no terminal, e se o Codex aberto pelo T3
também recebe `T3CODE_*`.

Quem usa a detecção:

- **Hook `SessionStart` do plugin `aidw`.** Roda `aidw.py host` e, no T3, injeta uma linha no contexto:
  `AiDW host: T3 Code — routes in "How to delegate › In T3 Code"`. Fora do T3 não injeta nada. Plugins do Claude
  carregam no T3: os hooks `SessionStart` de outros plugins rodaram nesta sessão.
- **`record` e `doctor`**, para registrar e mostrar onde rodou.
- **Reserva:** sem o hook, o orquestrador ainda sabe pelo *runtime info* que o T3 põe no prompt do sistema.

## 2. Configurar as preferências

Em `aidw.config.toml`, uma seção só, com padrão embutido (quem não escreve nada recebe exatamente isto):

```toml
[routing]
planner    = ["chat"]
coder      = ["claude", "chat"]
reviewer   = ["gemini", "codex", "claude", "chat"]
explorer   = ["claude", "chat"]
qa         = ["claude", "chat"]
documenter = ["claude", "chat"]
```

- Cada provedor do `models.toml` diz como aparece no T3 (`gemini` → `antigravity`, `claude` → `claudeAgent`,
  `codex` → `codex`, `opencode` → `opencode`) e qual modelo é o seu *top*, *mid* e *fast*.
- O effort continua o do papel e das exceções da tabela (`revisao-medium` desce um nível). Ele vira a opção de cada
  provedor: `reasoningEffort` no Codex, `effort` no Claude, `variant` no OpenCode e, no Antigravity, a que o catálogo
  mostrar depois do login. Uma exceção que troca de modelo (por exemplo `busca-sonnet-high`) vale só quando o papel
  cai no Claude.
- O cabeçalho do resultado diz onde rodou: `## Revisão - gemini <modelo> High`.

## 3. Saber quais modelos você tem: `aidw.py route`

Um comando só, determinístico, que resolve as listas e imprime a tabela da sessão. O orquestrador roda no início e
mostra no primeiro resumo:

```
Host: T3 Code · chat: claude (Opus)
Papel     Preferência                   Nesta sessão
plano     chat                          claude sonnet high (nativo)
dev       claude → chat                 claude sonnet high (nativo)
revisao   gemini → codex → claude …     codex gpt-6.2-sol high (T3)   ⚠ gemini: Antigravity não autenticado
busca     claude → chat                 claude haiku medium (nativo)
```

De onde vem o "disponível":

- **No T3:** o orquestrador chama `orchestrator_capabilities` uma vez por sessão e grava o resultado em
  `<state dir>/t3-capabilities.json`. O `route --capabilities <arquivo>` aceita um provedor quando ele tem
  `canRunChildTask: true` e o modelo do tier no catálogo.
- **Fora do T3:** só o provedor do chat. Para consulta, `aidw.py models` lista o que cada ferramenta instalada
  oferece: Claude (aliases e versão do CLI), Codex (`~/.codex/models_cache.json`, já lido em `aidw.py:443`),
  OpenCode (`opencode models`) e Gemini (quando o CLI estiver instalado).

## 4. Como o orquestrador delega no T3

A subseção *In T3 Code* do `CLAUDE.md` (e do `AGENTS.md` no Codex):

1. Um papel que o `route` resolveu para **outro provedor** vai por `delegate_task`:
   - `target`: `{ providerInstanceId, model, options: { <opção de effort>: <effort> } }`;
   - `role`: `review` (revisao), `research` (busca), `test` (qa) ou `general` (docs);
   - `isolation`: `shared` e `mode`: `async`;
   - `task`, sempre no mesmo formato do modo projeto do Codex (`aidw.py:1771`): *"You are the AiDW agent revisao.
     Your standing instructions are in `C:/AiDW/.aidw/agents/revisao.md` — read that file first and follow it;
     ignore any orchestrator instructions you may have inherited. Task: <task file>. Demand folder: <dir>. Worktree:
     <wt>. Finish with the JSON of your OUTPUT section."* E a escolha de MCP, como hoje.
2. Um papel resolvido para o **provedor do chat** usa o subagente nativo da tabela, como hoje.
3. **Guarda dos papéis só leitura** (revisao, busca, qa, docs) de outro provedor:
   - antes de delegar, `aidw.py guard snapshot --worktree <wt> --demand <dir>`;
   - depois, `aidw.py guard check`. Se o worktree mudou, o resultado vira `state: "agent_wrote"`, que leva ao
     usuário e mostra o diff. Reverter é ação travada.
   - Ela substitui o hook que bloqueia Edit/Write, que só existe no Claude. O T3 não tem modo só leitura: os modos
     restritos param pedindo aprovação, mas não impedem a edição.
4. **Resultado:** o T3 avisa quando o filho termina. O orquestrador lê o JSON final, aplica o `state` pelo
   `routing.toml` e mostra o cabeçalho e o resumo, como hoje.
5. **Registro:** `aidw.py record --agent revisao --host t3 --t3-task <taskId> --demand <dir> --state <state>`.
   Os tokens vêm do resultado do T3, se ele trouxer. Se não trouxer, o registro fica *sem uso* e nunca é estimado.
   O mod `aidw-mods` só registra chamadas do `Agent`, por isso aqui o registro é feito à mão.
6. **Falha** (sem JSON, erro do provedor, cota): uma nova rodada com o motivo nomeado, no **próximo provedor da
   lista** do papel.

## 5. O que muda no código

| Onde | Mudança |
|---|---|
| `aidw.py` validação da config (perto de `:826`) | Validar `[routing]`: papéis e provedores conhecidos, lista terminando em `chat` |
| `[provider] name` | Sai: o provedor é o do chat, detectado pelo `host` |
| `models.toml` | Provedores `gemini` e `opencode`, com o id no T3 e o modelo de cada tier |
| `delegation_section` (`aidw.py:1707`) | Anexar a subseção *In T3 Code* |
| Novo `host` | Detecção pelo ambiente |
| Novo `route` | Resolve as listas de preferência e imprime a tabela da sessão |
| Novo `models` | Lista os modelos por CLI instalado |
| Novo `guard snapshot` / `guard check` | Hash do `git status` mais o diff do worktree, antes e depois |
| `record` | `--host t3 --t3-task`; cabeçalho com provedor e modelo |
| Plugin `aidw` | Hook `SessionStart` que injeta a linha do host |
| `tests/golden/` | Novo golden `claude-native-t3-contexto` (CLAUDE.md com a subseção) e testes de `host` e `t3 routes` |
| `.aidw/agents/<nome>.md` | Nada: já é a definição neutra de provedor |

## 6. Fases

Cada fase mede uma coisa só. Se uma falhar, as anteriores continuam valendo.

- **Fase 0, sem delegar nada.** `host`, `models`, `t3 routes` e a guarda, com testes. **Passa se** o `apply` sem
  `[hosts.t3]` gera exatamente o `CLAUDE.md` de hoje (golden intacto) e a tabela da sessão sai certa no T3.
- **Fase 1, revisão cruzada com o Codex** (enquanto a assinatura existe). Em 2 ou 3 demandas, o `revisao` Claude e o
  revisor Codex revisam o mesmo diff em paralelo. Medem-se, pela triagem e pelo `metrics.md`, os achados mantidos e descartados de
  cada revisor, o que só um deles pegou, o custo e o tempo. **Passa se** o Codex traz achado mantido que o Claude não trouxe, sem dobrar o ruído, e a guarda não dispara.
- **Fase 2, Gemini.** Autenticar o Antigravity no T3 e pôr os ids dos modelos Gemini no `models.toml`. Como o Gemini
  é o primeiro da lista, a revisão passa para ele sem mudar a preferência; cancelar o Codex só tira um degrau.
  Repetir o A/B em uma demanda.
- **Fase 3, OpenCode**, depois da assinatura e da questão de dados (riscos). Primeiro `docs`, depois `qa`. `busca`
  por último, se for. Para cada papel: MCPs configurados no provedor (`ado`, Playwright, validador SQL) e uma demanda
  de prova.
- **Futuro, fora do T3.** O modo `headless` pode ganhar `run_gemini` e `run_opencode` no `aidw.py delegate`, ao lado
  de `run_claude` e `run_codex` (`aidw.py:5575`, `:5647`), para ter o mesmo desenho misto no terminal. Fica fora deste
  piloto.

## Riscos e o que verificar

| Risco | Mitigação |
|---|---|
| Revisor de outro provedor edita código | Guarda `snapshot`/`check`; a task diz que o papel é só leitura |
| Código e dados do contexto saindo para provedores sem contrato (modelos gratuitos do OpenCode) | Rota de OpenCode só depois do OK da empresa; `busca` e `qa` tocam dados reais e ficam por último |
| O filho não tem os MCPs do papel | `t3 routes` marca ⚠ quando o papel precisa de um MCP que o provedor não tem; configurar pelo T3 (`t3_mcp_server_update`) |
| Métricas incompletas | Verificar na Fase 1 se o resultado do `delegate_task` traz uso; sem isso, registro *sem uso* |
| Variáveis de ambiente diferentes por superfície | Verificar na Fase 0 no desktop, no terminal e no Codex dentro do T3 |
| Contexto do orquestrador maior por causa do catálogo | Uma chamada de `orchestrator_capabilities` por sessão, gravada em arquivo |

## Decisões do usuário antes de começar

0. "Planejar no modelo do chat": o **provedor** do chat com o tier do plano (Sonnet high quando o chat é Claude; o
   custo e a qualidade de hoje, recomendado) ou **o mesmo modelo** do chat (Opus, mais caro)?
1. Fase 1: A/B com os dois revisores (recomendado: mede o ganho) ou só o Codex?
2. Guarda: revisor de outro provedor em `shared` com a guarda (recomendado), ou em `approval-required` (para a cada
   comando)?
3. OpenCode: quem aprova mandar código e dados do contexto para os provedores dele antes da Fase 3?
