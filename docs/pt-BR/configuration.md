# Configuração

O que dá para configurar e onde: o `aidw.config.toml` da sua máquina, o contexto do time e o núcleo do AiDW; depois, o
idioma e perfis prontos.

## As três camadas

| Camada | Onde | Versionado | Quem muda | O que define |
|---|---|---|---|---|
| **Núcleo** | este repositório | sim | quem mantém o AiDW | agentes, skills, fluxo, regras de `state`, exceções de effort, catálogos de modelos e MCPs, políticas genéricas |
| **Contexto** | `contexts/<nome>/` | sim, repositório do time | o time | sistemas, regras por agente, políticas, permissões, MCPs obrigatórios, prefixo de branch, o idioma do contexto ([contexts.md](contexts.md)) |
| **Máquina** | `aidw.config.toml` | **não** | você | pastas dos projetos, roteamento por host, idioma da interface e nomes opcionais dos agentes |

Regra prática: o que é só seu vai no `aidw.config.toml`; o que o time inteiro deve seguir vai no contexto; o que vale
para qualquer time vai no núcleo.

Depois de mudar qualquer camada:

```powershell
python aidw.py install    # o plugin global do Claude (e o Codex, se você instalou)
```

E abra um chat novo. Para refazer o arquivo pelo wizard: `python aidw.py configure` (reescreve o arquivo; comentários
próprios se perdem). `python aidw.py configure --defaults [--language pt-BR]` grava a configuração padrão sem perguntar.

## `aidw.config.toml` campo a campo

O modelo é o `aidw.config.example.toml`; o `setup` cria o seu pelo wizard, que pergunta as pastas dos projetos, o idioma, os nomes dos agentes (opcional) e o contexto. O arquivo tem só
estas chaves:

| Chave | Padrão |
|---|---|
| `[ui] language` | `"en"` |
| `[workspace] project_dirs` | `[]` |
| `[agents.<papel>] name` (opcional) | o papel |

Todo o resto tem o padrão no código. As seções marcadas **avançado** abaixo continuam sendo lidas, então uma config
antiga segue funcionando sem mudança; o `python aidw.py doctor` (e o `apply --dry-run`) lista as linhas iguais ao
padrão, que podem sair. O **contexto padrão** não fica neste arquivo: o `python aidw.py context use <nome>` grava em
`state/config.json` (o `[context] active` de uma config antiga é lido até lá).

### Política por host

No T3, o chat planeja, revisa, define o roteiro de QA e acompanha os testes manuais. Valem as mesmas funções, provedores ligados e modelos do painel, com o modelo vindo das capabilities do provedor; planejador, revisor e planejamento de QA seguem inline. Com só o OpenCode ligado e nada escolhido, o trabalho delegado usa DeepSeek Flash pelo OpenCode Go em `variant=high`, subindo para `variant=max` depois de 2 falhas seguidas quando o catálogo oferece (senão fica em High com aviso). Provedor desligado ou ausente das capabilities para a rota com o nome dele.

No Codex e no Antigravity, o chat do host planeja, projeta e revisa. Eles usam só os próprios modelos: planejador, revisor e planejamento de QA ficam inline, todo papel delegado tem teto `mid` (nunca a família de topo do chat) e a complexidade sobe o effort. O coder roda `fast`/`mid`/`mid` com efforts `medium`/`high`/`xhigh` — Luna/Terra no Codex e Helium no Antigravity, limitados ao que o modelo aceita.

No Claude Code, o chat sempre orquestra; com o OpenCode ligado, também planeja e revisa. Três provedores de CLI podem ser ligados para a máquina com `python aidw.py providers on <nome>` (ou `/aidw providers`, ou o painel Provedores): **OpenCode** para exploração, código, documentação e testes automáticos; **Codex** para a segunda opinião do revisor; **Antigravity** para pesquisa na web. Com o OpenCode desligado, o plano, a revisão e os demais papéis ficam com os agentes nativos do Claude. Ligar um provedor vale para todos os chats do Claude Code da máquina já na próxima delegação; o que está rodando termina normalmente ([commands.md](commands.md#provedores-no-claude-code)).

Cada função escolhe o provedor com `python aidw.py providers assign <função> <provedor>` (um provedor de CLI é ligado junto no mesmo comando) e a família de modelo com `python aidw.py providers model <função> <família|auto>` (e `--provider <p>`): `explore`/`explorer` (`claude`, `opencode`, `codex`, `antigravity`), `code`/`coder`, `docs`/`documenter` e `tests`/QA massa e automáticos (`claude`, `opencode`, `codex`), `research`/`researcher` (`claude`, `antigravity`) e `second_opinion`/revisor (`none`, `codex`, `antigravity`). Os padrões são `opencode`, exceto `research` (`antigravity`) e `second_opinion` (`codex`). O modelo padrão é `auto`; a família escolhida é guardada sem a versão, e o effort continua vindo da matriz (ou de `[routing.providers.*]` no processo do Claude Code), limitado ao que o modelo aceita.

### `[execution] providers` no contexto

```toml
[execution]
providers = ["claude", "opencode", "codex", "antigravity"]   # padrão: todos
```

O `context.toml` de um contexto pode restringir quais provedores de CLI podem ser ligados no Claude Code. Os nomes públicos são `claude`, `opencode`, `codex` e `antigravity` (`claude` está sempre ligado). Um provedor fora da lista aparece como bloqueado em `aidw.py providers` e no painel Provedores, não pode ser ligado e o `route` não manda trabalho para ele. Esta configuração é do contexto, não do `aidw.config.toml`.

### `[routing.providers.*]`

Em `orchestrator/config/routing.toml` (o `routing.toml` de um contexto pode sobrescrever):

```toml
[routing.providers.codex]        # segunda opinião do revisor
tier = "top"
effort = "high"

[routing.providers.antigravity]  # pesquisa na web do pesquisador
tier = "mid"
effort = "medium"
```

O `tier` escolhe a família de modelo na régua (`top`, `mid`, `fast`) e o `effort` define o esforço dessas execuções de CLI, independentemente da matriz de complexidade. Valem só com o provedor ligado no Claude Code, para o pesquisador no Antigravity e para a segunda opinião no Codex (funções de trabalho no Antigravity, e segunda opinião no Antigravity, usam a matriz do papel; a segunda opinião no Codex mantém estes valores). Uma família escolhida para a função substitui a família do tier; o `effort` continua limitado ao que o modelo aceita.

### `[workspace]`, e `[worktree]` (avançado)

```toml
[workspace]
project_dirs = ["C:/Repos", "C:/Legado"]   # os seus repositórios; liberados para o orquestrador e todos os agentes

[worktree]
root = "C:/wt"            # <root>/<demanda>/<repo>; curta e fora de qualquer repositório
```

A raiz padrão é `C:/wt` no Windows e `~/wt` nos outros sistemas. Um caminho curto evita o limite de 260 caracteres do
Windows em projetos .NET e Node.

### `[mcp]` (avançado)

```toml
[mcp]
enabled = ["playwright", "chrome-devtools", "figma", "context7"]   # chaves do config/mcp.toml (este é o padrão)
```

Os MCPs que o contexto exige (`required_mcp`) são conferidos pelo `doctor` independentemente desta lista.

### `[ui]` — idioma

```toml
[ui]
language = "pt-BR"        # tag BCP-47: "en", "pt-BR", "es"... Padrão "en"
```

### Idioma

Duas configurações, uma herdando da outra:

| Configuração | Onde | Padrão | Controla |
|---|---|---|---|
| `[ui] language` | `aidw.config.toml` | `en` | o idioma em que o orquestrador fala com você, e a faixa e os painéis do `aidw-mods` (qualquer tag `pt*` mostra em português; o resto, em inglês) |
| `language` | no topo do `contexts/<nome>/context.toml` | o `[ui] language` | o conteúdo do contexto e dos artefatos da demanda (planos, relatórios, revisões, tarefas) |

- **Os nomes de arquivo são sempre em inglês** (`plan-<id>.md`, `metrics.md`…), qualquer que seja o idioma.
- O wizard pergunta o idioma da interface (passo 3, antes do contexto, para que um contexto criado ali herde);
  `python aidw.py context create <nome> --language <tag>` define o idioma de um contexto.
- `python aidw.py status --agents` mostra os dois, por exemplo ``Language: UI Portuguese (Brazil) (`pt-BR`); demand artifacts Portuguese (Brazil) (`pt-BR`) (inherited from the UI)``.
- Depois de mudar qualquer um: `install` e um chat novo.

### `[policies]` (avançado)

```toml
[policies]
deny = ["Bash(git push --force *)", "Read(**/.env)"]   # bloqueado sempre (substitui a lista padrão)
ask = ["Bash(npm publish *)"]                           # sempre pede OK (vence qualquer allow)
```

Somam às regras do contexto. A lista `deny` padrão bloqueia force push, `reset --hard`, `clean -f` e a leitura de
arquivos `.env`, no Bash e no PowerShell. Definir `deny` **substitui** essa lista: mantenha os itens padrão (estão no
`aidw.config.example.toml`) e acrescente os seus.

### `[review] auto_triage`

```toml
[review]
auto_triage = "off"       # padrão; "suggestions" decide sugestões acordadas sem perguntar
```

- **`off` (padrão):** todo achado da revisão vai para você.
- **`suggestions`:** `CRITICO` e `IMPORTANTE` sempre vão para você, e uma dúvida (`DUVIDA`) também. Uma `SUGESTAO` só é
  decidida sem perguntar quando o revisor recomenda a mesma coisa que o orquestrador; se discordarem, vai para você.
  Quando quem revisa é o próprio chat (rota inline, como com o OpenCode ligado), a recomendação é a dele: só decide
  `discard` ou um `keep` que não muda comportamento; o resto vai para você.
- A decisão automática fica gravada em `triage-<id>-r<N>.md` com o motivo terminando em `Decided by: auto` e aparece no
  `USER_REVIEW`, onde você pode reverter (reverter → `CODER_FIX`).
- Para voltar ao padrão, tire a linha ou ponha `off`, rode `install` e abra um chat novo; valor desconhecido é erro na
  configuração.

### `[agents.<papel>]`

```toml
[agents.reviewer]
name = "revisor"          # nome que aparece no chat (aceita acento e espaço); sem ele, o papel
# avançado — só para diferir do padrão na matriz de roteamento:
enabled = true            # false = o orquestrador nunca delega a ele
model = "sonnet"          # chave do config/models.toml; sem ela, o `aidw.py route` escolhe pela complexidade
effort = "high"           # sobrepõe o effort quando o roteador não é usado
skills = ["code-review", "verify-premise"]
preload = ["code-review"]
```

| Papel | Tier padrão (`light` / `standard` / `complex`) | Effort padrão |
|---|---|---|
| `orchestrator` | o modelo do chat — nunca é sobrescrito pela configuração de agente | o effort do chat |
| `planner` | `mid` / `mid` / `top` (**piso:** `mid high`) | `high` |
| `explorer` | `fast` / `fast` / `mid` | `medium` / `medium` / `high` |
| `coder` | `mid` / `mid` / `top` | `medium` / `high` / `medium` |
| `reviewer` | `mid` / `mid` / `top` (**piso:** `mid high` r1) | `high` (rodada de correção: `mid low`/`medium`) |
| `qa` | `mid` / `mid` / `mid` | `medium` / `medium` / `high` |
| `documenter` | `fast` / `fast` / `fast` | `medium` |

Vêm da `[routing.matrix]` do `orchestrator/config/routing.toml` e da régua de famílias do `config/models.toml`
([agents.md](agents.md#modelos-e-roteamento)).

- Cada `[agents.<papel>]` vai por cima do padrão daquele papel: uma config que nomeia um agente mantém todos os outros
  com o padrão. Um papel que saiu (`api-db`, `bug-hunter`, `security`) é erro: o `python aidw.py migrate --apply` o
  remove uma vez.
- Os nomes antigos das skills do núcleo (`verificar-premissa`, `preparar-worktree`) não são mais lidos: o `python aidw.py migrate --apply` os reescreve uma vez.
- Nomes que colidem com agentes do CLI (`plan`, `explore`, `default`…) são recusados.

### Economizar a sessão (plano menor)

```toml
[agents.coder]
effort = "medium"

[agents.reviewer]
effort = "medium"
```

E no dia a dia: "essa correção é pequena, use o coder medium". O `metrics.md` e o `orchestrator-metrics.md` mostram
onde o consumo está — em geral no chat do orquestrador; um modelo mais barato no chat é a maior economia.

### Front-end

```toml
[mcp]
enabled = ["playwright", "chrome-devtools", "figma", "context7"]
```

O Figma precisa de autenticação uma vez (Claude: `/mcp` → figma → Authenticate; Codex: `codex mcp login figma`).

### Nomes e idioma próprios

```toml
[ui]
language = "pt-BR"

[agents.coder]
name = "Dev"

[agents.reviewer]
name = "Revisor de Código"
```

Os textos do contexto usam `{{agent:<papel>}}` e acompanham o nome novo.

## Os arquivos de configuração do núcleo

Mudanças aqui valem para todos que usam o AiDW: faça por PR.

| Arquivo | O que define |
|---|---|
| `config/models.toml` | Catálogo de modelos e **régua de famílias**: `[providers.<p>]` (famílias `top`/`mid`/`fast`, `chat_only`), `[models.*]` (`model_id`, `label`, `tiers`, `efforts`, `min_cli`, `alias`) |
| `orchestrator/config/routing.toml` | `[rules]` (`state` → ação, inclusive `agent_wrote`), `[routing.matrix.<papel>]` (`light`, `standard`, `complex` e `floor` opcional) e `[routing.providers.codex]` / `[routing.providers.antigravity]` (`tier`, `effort` da segunda opinião e da pesquisa na web); nos hosts Codex e Antigravity a matriz tem teto `mid` |
| `config/mcp.toml` | Catálogo de MCPs: comando ou URL, `auth`, `allow`, os papéis que podem usar (`agents`), `use_when`, `triggers` e `worker_args` (argumentos extras nos workers de CLI) |
| `orchestrator/ORCHESTRATOR.md` · `FIX.md` · `SURVEY.md` · `ASK.md` · `INVESTIGATE.md` · `CARD.md` · `KB_REVIEW.md` · `REFINE.md` · `EXPLAIN.md` | Um por modo do `/aidw` (`MODE_SOURCES` no `aidw.py`): o núcleo do orquestrador (`go`), o caminho curto (`fix`) e os orquestradores enxutos do `survey`, `ask`, `investigate`, `card`, `kb-review`, `refine` e `explain`. O frontmatter traz o título, o resumo e o uso da tabela do roteador, os papéis para os quais um modo enxuto delega e as referências que ele inclui; o texto antes do 1º título é a introdução do modo. O `install` gera cada um como `skills/aidw/modes/<modo>.md`, e a parte comum (runtime, delegação, skills, sistemas, policies) uma vez só no `skills/aidw/SKILL.md` |
| `orchestrator/reference/` | O que o orquestrador lê sob demanda (`short-path`, `testing`, `pr-review`, `pr-triage`, `survey`, `ui-options`) |
| `orchestrator/templates/` | Modelos em inglês para preencher: `PRODUCT.md`, `DESIGN.md` e `SECURITY.md` dos sistemas ([contexts.md](contexts.md#modelos-do-produto-do-desenho-e-da-segurança)) e o `README.md` da base de conhecimento |
| `orchestrator/policies/` | Políticas genéricas: git, banco, produção, segredos, permissões |
| `agents/`, `skills/`, `workflows/` | Agentes, skills e workflows |

## O que fica fora do AiDW

O `install` acrescenta ao `~/.claude/settings.json` só os itens do AiDW (regras de permissão, pastas liberadas,
variáveis de ambiente) e remove só o que ele mesmo gravou. Ele **não** grava `model` nem `effortLevel`: o modelo do chat
é o que você escolhe. O seu `~/.claude/CLAUDE.md` e as suas configurações pessoais do CLI continuam seus.
