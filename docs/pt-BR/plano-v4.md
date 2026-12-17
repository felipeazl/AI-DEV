# Plano v4: AiDW simples, multimodelo e com entrada única

Rascunho (2026-12-17), aprovado nas decisões abaixo. Objetivo: o AiDW **o mais simples possível de entender e de
usar**, sem perder qualidade, e **genérico**: roda em qualquer computador, com qualquer modelo e qualquer contexto.
Nada específico de empresa ou pessoa fica no AiDW: isso mora no contexto.

O detalhe do T3 Code está em [piloto-t3.md](piloto-t3.md). O levantamento que embasa os números foi feito em
2026-12-17, com evidência `arquivo:linha`.

## Decisões (2026-12-17)

| # | Decisão |
|---|---|
| 1 | Níveis de complexidade **por entrega**, calculados pelo `aidw.py`, com piso de qualidade e calibração por métricas |
| 2 | A revisão roda num provedor **diferente do dev** |
| 3 | Conferência cruzada do plano só nas entregas complexas |
| 4 | O plano roda no **provedor do chat**, com o perfil do plano (tier e effort) |
| 5 | Sai o modo projeto; o headless e o Codex **mudam de forma** (seções D e C2/C3) |
| 6 | `/aidw <texto>` substitui os comandos; ficam também `/aidw:list` e `/aidw:done`, que rodam em outros momentos |
| 7 | Docs nos dois idiomas, revisadas: sai o desatualizado e o desnecessário, e fica só o genérico |
| 8 | Claude, Codex e Gemini funcionam **também fora do T3** |
| 9 | Sempre o modelo **mais recente** de cada categoria, com o Claude como régua |
| 10 | A execução é escolhida por **perfil local**, separado do contexto, com política de provedores, qualidade e custo |

## Onde estamos

| Peça | Hoje |
|---|---|
| `aidw.py` | 6.506 linhas: ~730 só do Codex, ~260 só do headless, ~400 só do modo projeto |
| Comandos do chat | 11 skills geradas, ~420 KB quase iguais (`fix` difere de `go` em 16 linhas) |
| Agentes gerados | 6 definições viram 14 arquivos por destino (cada exceção de effort é uma cópia do prompt) |
| Golden tests | 11.180 linhas, nenhuma cobrindo o plugin, que é o que se usa |
| Config do usuário | ~120 linhas, quase tudo igual ao padrão do código |

**Bug de qualidade:** a tabela `[rules]` do `routing.toml` (`state` → próxima ação) não entra em nenhum prompt. Das
chaves `existing_work_found`, `exploration_complete` e `plan_needs_exploration`, só a última aparece no `go/SKILL.md`
e no `CLAUDE.md` gerados. O override do contexto nunca chega ao modelo.

## A. Entrada única

- **`/aidw <texto>`:**
  - Se a 1ª palavra é um modo (`/aidw survey 1234`), vai direto.
  - Senão, o roteador sugere o modo pelo texto e pergunta, com a sugestão primeiro.
  - Modos: go, fix, survey, pr-review, investigate, ask, card, refine, explain, kb-review, knowledge, context, exit,
    diff, e os do contexto (ex.: chamado).
- **`/aidw:list` e `/aidw:done`** continuam comandos próprios.
- **Escolhido o modo,** o roteador lê o arquivo de instruções dele antes do 1º passo. As instruções comuns (runtime,
  time, delegação, MCP, sistemas, policies) ficam numa skill só.
- **Testes:** texto → modo sugerido, e cada modo tem o seu arquivo.
- **Sai:** `LEAN_MODES`/`FIX_INTRO`, a maior parte de `orchestrator_skill`, os laços que geram 11 skills, o
  `MODE_SKILLS` do guard e as cópias da lista de comandos nos docs, que passam a ser geradas.

## B. Papéis, perfis e a camada de decisão

O AiDW separa três coisas que não devem se misturar:

| Camada | Responsabilidade |
|---|---|
| AiDW | Fluxo SDD, papéis, critérios de qualidade, complexidade e roteamento |
| Contexto | Regras de negócio, sistemas, dados e ferramentas específicos |
| Perfil local | Provedores autorizados, preferências de papéis, limites de custo e disponibilidade naquele computador |

**Onde fica (decisão de 2026-12-17):** o perfil é escolhido na configuração inicial (`setup`/`configure`) e gravado
só na config local, `aidw.config.toml`, que já está no `.gitignore`. O repositório traz apenas o exemplo
(`aidw.config.example.toml`) e a documentação dos quatro perfis. Nesta máquina fica configurado o `work`, com Claude e
Gemini (sem Codex); `personal` e `custom` ficam só documentados por enquanto.

O perfil fica fora do contexto e não contém dados de empresa ou pessoa. Ele é resolvido a cada sessão a partir do
provedor do chat, das ferramentas instaladas e dos catálogos autenticados. Provedor ausente ou sem o modelo necessário
é simplesmente pulado, com o motivo registrado pelo `route`.

### Perfis predefinidos

| Perfil | Quando usar | Orquestração | Planejamento e desenvolvimento | Revisão | Busca e QA | Docs |
|---|---|---|---|---|---|---|
| `native` | Uma única ferramenta disponível | chat | chat | chat | chat | chat |
| `work` | Chat Claude com segundo provedor contratado | chat Claude | Claude, depois chat | **Gemini, depois Claude** (decisão de 2026-12-17: o Codex não revisa no `work`) | Claude, depois chat | **Gemini, depois Claude** (sem Codex no `work`) |
| `personal` | Chat Codex com Gemini e OpenCode autorizados | chat Codex | Codex, depois Gemini | Gemini, depois Codex | Codex, depois OpenCode | Codex, depois OpenCode |
| `custom` | Outra combinação aprovada | configuração explícita | configuração explícita | configuração explícita | configuração explícita | configuração explícita |

`work` e `personal` são políticas de preferência, não promessa de disponibilidade. Se o Gemini não estiver
autenticado no `personal`, Codex executa as etapas previstas para ele. O perfil nunca escolhe Claude no `personal`.
O modelo do chat sempre orquestra. Modelos de chat como Astra ou Fable não são escolhidos para agentes.

O OpenCode começa em tarefas com menor risco de qualidade e maior potencial de economia, nesta ordem: documentação,
busca, QA e desenvolvimento simples. Desenvolvimento complexo, plano e revisão só entram nessa rota após métricas
comparáveis comprovarem o piso de qualidade. Busca ou QA que leiam dados sensíveis exigem a autorização aplicável
antes de qualquer provedor externo receber esse contexto.

**Perfil técnico por delegação**, igual para todo provedor: um tier (*top*, *mid*, *fast*) e um effort. A
complexidade é calculada por delegação, não só pela demanda. Uma entrega crítica ainda pode delegar documentação
simples, e uma revisão pode exigir nível alto por envolver autenticação, dados, contratos ou uma correção falha.

| Papel | Leve | Padrão | Complexa | Piso |
|---|---|---|---|---|
| plano | mid high | mid high | top high | mid high |
| dev | mid medium | mid high | top medium | — |
| revisão | mid high | mid high | top high | mid high na 1ª rodada |
| revisão de correção | mid low | mid medium | mid medium | — |
| busca | fast medium | fast medium | mid high | — |
| qa | mid medium | mid medium | mid high | — |
| docs | fast medium | fast medium | fast medium | — |

O perfil determina a ordem de provedores da tabela anterior. O `route` mantém a revisão em um provedor diferente do
desenvolvimento quando há alternativa autorizada. Sem alternativa, cria um revisor novo no mesmo provedor e registra
essa limitação.

As rodadas de uma etapa mantêm o provedor da 1ª, salvo indisponibilidade.

**`aidw.py route` antes de cada delegação:**
- Entrada: papel, demanda, entrega e rodada.
- Saída: provedor, modelo, effort, **como** delegar (subagente nativo, T3 ou executor) e o **motivo**.
- O nível sai dos sinais do bloco *Complexidade* de cada entrega do plano: contrato entre sistemas, migration ou SQL
  de escrita, concorrência, performance, autenticação, legado sem testes, número de arquivos e de sistemas. Também
  entram o tipo do card, os story points do levantamento e a rodada (1ª revisão, revisão de correção, correção que
  já falhou).
- O orquestrador só sobe um nível, e com motivo nomeado. Nunca desce abaixo do piso.
- O `metrics.md` guarda o nível e os sinais, e um relatório cruza nível × provedor × achados mantidos × rodadas ×
  custo para calibrar a tabela e decidir se uma rota econômica pode avançar para tarefas mais exigentes.

**De 14 para 6 agentes.** O `Agent` do Claude Code aceita `model` e `effort` por chamada, então as exceções deixam
de ser arquivos. A trava do mod passa a conferir a chamada contra a saída do `route`.

## C. Régua de modelos: o Claude como referência, sempre o mais recente

Cada provedor declara **famílias**, não versões. O `aidw.py` resolve a família para o modelo mais novo disponível.

| Tier (régua Claude) | Claude | Codex | Gemini |
|---|---|---|---|
| top = Opus | `opus` | família `sol` | família `carbon` |
| mid = Sonnet | `sonnet` | família `terra` | família `neon` |
| fast = Haiku | `haiku` | família `luna` | família `hydrogen` |
| *fora dos agentes* = Fable | `fable` | família `astra` | — |

- **A linha "fora dos agentes"** é de modelos que nenhum agente usa: só aparecem como o modelo do chat, quando o
  usuário escolhe um deles para conversar (e o chat é sempre o orquestrador). Decisão de 2026-12-17: o Astra está mais
  perto do Fable que do Opus, então fica fora dos agentes por enquanto.
- **No chat Codex,** Astra pode orquestrar e analisar a demanda, enquanto os agentes usam Sol, Terra ou Luna. O
  `route` nunca promove Astra para uma delegação por causa da complexidade.
- **Só o Claude resolve sozinho.** O Claude Code resolve `opus`/`sonnet`/`haiku` para o mais novo.
- **Codex e Gemini: o `aidw.py` escolhe a maior versão da família** somente depois de encontrar essa família no
  catálogo disponível do ambiente. Não assume identificadores nem disponibilidade de uma assinatura. A instalação
  informa quais famílias o CLI, Antigravity ou T3 expõem antes de o `route` aceitá-las.
- **De onde vem a equivalência inicial:** o posicionamento que cada fornecedor dá aos próprios modelos, ajustado pelo
  uso.
  - OpenAI: Astra "highest intelligence", Sol "balanced", Terra "fast and efficient", Luna "fastest and most
    cost-effective". Sol, Terra e Luna são o mapeamento que o `models.toml` já usa (decisão de 2026-09-30).
  - Gemini: Carbon, Neon e Hydrogen são a hipótese inicial de top, mid e fast. Essa associação só entra em uso se o
    catálogo autenticado apresentar as famílias e as métricas locais confirmarem o piso de qualidade. Outra família
    permanece sem tier até decisão explícita.
- **`aidw.py models`** mostra, por provedor, o modelo resolvido em cada tier e avisa quando aparece uma **família
  nova** que ainda não está na régua (ex.: uma `gpt-7-nova`). O usuário põe a família num tier com uma linha de
  config; o AiDW não adivinha.
- A régua é o ponto de partida; as métricas da seção B dizem se uma equivalência precisa mudar.

## D. Provedores: adaptadores, dentro e fora do T3

Um **adaptador** por provedor (Claude, Codex, Gemini e, quando habilitado, OpenCode) com a mesma interface. Cada
adaptador declara descoberta de modelos, chamada, isolamento, resultado e medição. Uma rota só fica disponível após o
adaptador passar no teste de contrato daquele ambiente.

| Função | Claude | Codex | Gemini |
|---|---|---|---|
| Instalar para o chat | plugin (`aidw`, `aidw-mods`) | agentes e skills `aidw-*` | extensão do Gemini CLI (`gemini-extension.json` com `contextFileName` e MCPs) |
| Subagente nativo | `Agent` (`model`, `effort`) | `spawn_agent` | subagentes do CLI (`model`, `tools`, `mcpServers` no frontmatter) |
| Executor (outro provedor, fora do T3) | `claude -p` | `codex exec` | `gemini -p -m <modelo resolvido> --output-format json` |
| Só leitura no executor | ferramentas de edição negadas | sandbox read-only | `--approval-mode plan` |
| Uso de tokens | resultado do `Agent` / JSON do `-p` | sessão do Codex (já lido hoje) | JSON do `-p` |

**Como cada papel é executado:**

| Situação | Como |
|---|---|
| Papel no **mesmo provedor do chat** | subagente nativo, como hoje |
| Outro provedor, **no T3** | `delegate_task` ([piloto-t3.md](piloto-t3.md)) |
| Outro provedor, **fora do T3** | o executor: `aidw.py delegate --provider <p>`, processo em segundo plano. O antigo modo headless vira isto, em vez de sair |

**Antigravity.** No T3 ele pode fornecer Gemini depois da autenticação. Fora do T3 o adaptador tenta o Gemini CLI
quando ele estiver instalado e autenticado. Uma interface adicional só entra como adaptador após documentação e
teste de integração.

**Sem o segundo provedor disponível,** o perfil aplica a própria queda prevista. `work` termina em Claude/chat e
`personal` termina em Codex. Isso mantém o modo de um provedor, sem cruzar contas ou computadores.

## E. Cortes

| # | Corte | Some | O que garante a qualidade |
|---|---|---|---|
| C1 | **Modo projeto** (`apply` gerando arquivos na raiz, `chat`, o `CLAUDE.md` de 53 KB nos chats de manutenção) | ~400 linhas | Golden do **plugin** e dos adaptadores (hoje o plugin não tem); `apply --dry-run` como validador |
| C2 | **Headless como modo** (`[delegation]`) | a chave e ~2.400 linhas de golden | O código vira o executor da seção D, com teste de cada provedor (comando montado e JSON lido) |
| C3 | **Codex espalhado no código** | ~730 linhas espalhadas viram o adaptador Codex | Mesma interface e testes dos outros adaptadores |
| C4 | **Config do usuário em ~5 chaves**: `ui.language`, `workspace.project_dirs`, `execution.profile`, `agents.<papel>.name` e, se quiser, `[routing]` e a régua | ~70 linhas de `render_config`, quase todo o wizard de agentes | `status` mostra perfil, provedores detectados e a config resolvida. Corrigir o merge "tudo ou nada" de `[agents]` e levar `[context] active` para `state/` |
| C5 | **Regras de roteamento no prompt** | uma indireção morta | É correção: as `[rules]` mescladas com as do contexto entram na skill gerada |
| C6 | **Nomes legados** | ~300 linhas em Python e TS | Antes, uma migração única da config e das pastas de demanda |
| C7 | **CLI menor**: `show` → `status`, `record-orchestrator` → `record --orchestrator`, `context upstream` → `context check` | ~150 linhas | Testes ajustados |

## F. Docs: simples e genéricas

- **Revisar cada página** contra o código: sai o que está desatualizado, o que repete outra página e o que é detalhe
  de implementação sem uso para quem usa. A meta é um caminho curto: o que é o AiDW → instalar → `/aidw` → como o
  fluxo decide → configurar → criar um contexto.
- **Nada específico de empresa ou pessoa no AiDW.** Exemplos com nomes genéricos. Hoje, nos arquivos versionados fora
  de `contexts/`, só sobram nomes de sistema de exemplo em comentários e testes (`aidw.py:3407`, `:3490`,
  `tests/test_apply.py:1173`, `artifacts.test.ts:34`).
- **Trava automática.** O contexto declara os termos sensíveis dele (`[privacy] terms` no `context.toml`). Um teste e
  o `doctor` falham se algum desses termos aparecer num arquivo versionado do AiDW. Assim a regra vale para qualquer
  contexto sem o AiDW conhecer nenhum.
- **Rascunhos.** Este plano e o `piloto-t3.md` entram em `docs/` só na forma final, revisados.
- Tabelas de comandos geradas; README aponta para `commands.md` em vez de repetir.

## Fases

Uma PR por fase. Cada fase passa nos testes do `aidw.py` e nos do mod antes da próxima.

| Fase | O quê | Passa se |
|---|---|---|
| F1 | C5 (regras no prompt), C6 (migração e legados), C7 (CLI) | Testes verdes; uma demanda aberta continua de onde estava |
| F2 | C1 (plugin, golden do plugin) e C4 (config enxuta) | Golden cobre o plugin; `status` mostra a mesma config resolvida de antes |
| F3 | A (`/aidw`, mais `list` e `done`) | Cada modo antigo tem um caminho no roteador |
| F4 | B e C: `route`, régua, 6 agentes, bloco *Complexidade*, perfis locais e trava do mod pelo `route` | **Piloto de desenvolvimento** com métricas por nível e perfil `native` |
| F5 | D: adaptadores Codex e Gemini, executor fora do T3, perfis `work` e `personal`, e o T3 (`host`, `delegate_task`, guarda) | A/B da revisão cruzada em 2 ou 3 demandas e queda comprovada por perfil |
| F6 | OpenCode no perfil `personal`, restrito inicialmente a docs, busca e QA, após teste de contrato e política de dados | Métricas mostram custo, qualidade e limites da rota antes de ampliar o escopo |
| F7 | F: docs revisadas e a trava de termos sensíveis | Leitura de ponta a ponta sem referência quebrada; teste de privacidade verde |
