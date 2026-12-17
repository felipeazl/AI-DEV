# Configuração

O que dá para configurar e onde: o `aidw.config.toml` da sua máquina, o contexto do time e o núcleo do AiDW; depois, o
idioma e perfis prontos.

## As três camadas

| Camada | Onde | Versionado | Quem muda | O que define |
|---|---|---|---|---|
| **Núcleo** | este repositório | sim | quem mantém o AiDW | agentes, skills, fluxo, regras de `state`, exceções de effort, catálogos de modelos e MCPs, políticas genéricas |
| **Contexto** | `contexts/<nome>/` | sim, repositório do time | o time | sistemas, regras por agente, políticas, permissões, MCPs obrigatórios, prefixo de branch, o idioma do contexto ([contexts.md](contexts.md)) |
| **Máquina** | `aidw.config.toml` | **não** | você | pastas dos projetos, perfil de execução, idioma da interface e nomes opcionais dos agentes |

Regra prática: o que é só seu vai no `aidw.config.toml`; o que o time inteiro deve seguir vai no contexto; o que vale
para qualquer time vai no núcleo.

Depois de mudar qualquer camada:

```powershell
python aidw.py install    # o plugin global do Claude (e o Codex, se você instalou)
```

E abra um chat novo. Para refazer o arquivo pelo wizard: `python aidw.py configure` (reescreve o arquivo; comentários
próprios se perdem). `python aidw.py configure --defaults [--language pt-BR]` grava a configuração padrão sem perguntar.

## `aidw.config.toml` campo a campo

O modelo é o `aidw.config.example.toml`; o `setup` cria o seu pelo wizard, que pergunta o perfil de execução e os
provedores dele, as pastas dos projetos, o idioma, os nomes dos agentes (opcional) e o contexto. O arquivo tem só
estas chaves:

| Chave | Padrão |
|---|---|
| `[ui] language` | `"en"` |
| `[workspace] project_dirs` | `[]` |
| `[execution] profile` e `providers` | `"native"`, `[]` (o provedor do chat) |
| `[agents.<papel>] name` (opcional) | o papel |

Todo o resto tem o padrão no código. As seções marcadas **avançado** abaixo continuam sendo lidas, então uma config
antiga segue funcionando sem mudança; o `python aidw.py doctor` (e o `apply --dry-run`) lista as linhas iguais ao
padrão, que podem sair. O **contexto ativo** não fica neste arquivo: o `python aidw.py context use <nome>` grava em
`state/config.json` (o `[context] active` de uma config antiga é lido até lá).

### Perfil de execução

```toml
[execution]
profile = "native"              # native | work | personal | custom
providers = ["claude"]          # os provedores que esta máquina pode usar: claude, codex, gemini ([] = o do chat)
```

| Perfil | Quando usar |
|---|---|
| `native` | Uma ferramenta só: o provedor do chat roda todas as etapas (padrão). |
| `work` | Principal **Claude** (`planner`, `coder`, `explorer`, `qa`), secundário **Gemini** (`reviewer`, `documenter`) e **Codex** só se ambos falharem. |
| `personal` | **Codex** principal, **Gemini** secundário (`reviewer`, `documenter`); nunca seleciona Claude. |
| `custom` | Ordem explícita por papel em `[routing]`. |

O perfil fica **só na config local** (`aidw.config.toml` não é versionado; o modelo só traz comentários e exemplos). Ele
descreve esta máquina, nunca um time ou uma pessoa. Perfil ou provedor desconhecido é erro. O `aidw.py route` aplica o
perfil junto com os sinais `Complexity:` da entrega, os pisos e a régua de famílias (`aidw.py models`). No T3 Code,
os provedores e modelos disponíveis vêm de `state/t3-capabilities.json` (gravado a partir de `orchestrator_capabilities`).

Sobreposições opcionais desta máquina no `aidw.config.toml`:

```toml
[models.codex]
top = "sol"                     # sobrescreve a família de um tier na régua (`aidw.py models` avisa família nova)

[routing]
reviewer = ["gemini", "claude", "codex", "chat"]   # ordem personalizada para um papel (ou profile = "custom")
```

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
([agents.md](agents.md#onde-ficam-os-padrões)).

- Cada `[agents.<papel>]` vai por cima do padrão daquele papel: uma config que nomeia um agente mantém todos os outros
  com o padrão. Um papel que saiu (`api-db`, `bug-hunter`, `security`) é erro: o `python aidw.py migrate --apply` o
  remove uma vez.
- Os nomes antigos das skills do núcleo (`verificar-premissa`, `preparar-worktree`) não são mais lidos: o `python aidw.py migrate --apply` os reescreve uma vez.
- Nomes que colidem com agentes do CLI (`plan`, `explore`, `default`…) são recusados.

## Perfis

### Padrão

O que o wizard grava (`profile = "native"`), ou `work` (principal Claude, secundário Gemini para revisão e docs,
Codex só se ambos falharem). O `aidw.py route` equilibra custo e qualidade por delegação sem config extra.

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
| `orchestrator/config/routing.toml` | `[rules]` (`state` → ação, inclusive `agent_wrote`) e `[routing.matrix.<papel>]` (`light`, `standard`, `complex` e `floor` opcional) |
| `config/mcp.toml` | Catálogo de MCPs: comando ou URL, `auth`, `allow`, os papéis que podem usar (`agents`), `use_when` e `triggers` |
| `orchestrator/ORCHESTRATOR.md` · `FIX.md` · `SURVEY.md` · `ASK.md` · `INVESTIGATE.md` · `CARD.md` · `KB_REVIEW.md` · `REFINE.md` · `EXPLAIN.md` | Um por modo do `/aidw` (`MODE_SOURCES` no `aidw.py`): o núcleo do orquestrador (`go`), o caminho curto (`fix`) e os orquestradores enxutos do `survey`, `ask`, `investigate`, `card`, `kb-review`, `refine` e `explain`. O frontmatter traz o título, o resumo e o uso da tabela do roteador, os papéis para os quais um modo enxuto delega e as referências que ele inclui; o texto antes do 1º título é a introdução do modo. O `install` gera cada um como `skills/aidw/modes/<modo>.md`, e a parte comum (runtime, delegação, skills, sistemas, policies) uma vez só no `skills/aidw/SKILL.md` |
| `orchestrator/reference/` | O que o orquestrador lê sob demanda (`short-path`, `testing`, `pr-review`, `pr-triage`, `survey`) |
| `orchestrator/policies/` | Políticas genéricas: git, banco, produção, segredos, permissões |
| `agents/`, `skills/`, `workflows/` | Agentes, skills e workflows |

## O que fica fora do AiDW

O `install` acrescenta ao `~/.claude/settings.json` só os itens do AiDW (regras de permissão, pastas liberadas,
variáveis de ambiente) e remove só o que ele mesmo gravou. Ele **não** grava `model` nem `effortLevel`: o modelo do chat
é o que você escolhe. O seu `~/.claude/CLAUDE.md` e as suas configurações pessoais do CLI continuam seus.
