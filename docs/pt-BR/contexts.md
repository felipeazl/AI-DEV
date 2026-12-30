# Contextos

[English](../contexts.md)

O AiDW sabe **como** trabalhar. O contexto diz **onde**: seus sistemas, como cada um compila, as regras do time, o que
precisa de aprovação e o que as demandas anteriores ensinaram. É um repositório Git privado em `contexts/<nome>/`, ignorado
por este. Sem contexto, o AiDW usa regras genéricas.

## Criar e usar

- `/aidw context create` lê seus repositórios, faz perguntas e monta um.
- `/aidw context use <nome>` torna-o o padrão. `python aidw.py context check` valida.
- `/aidw go -<nome> 1234` usa outro contexto em uma demanda; `-NC` não usa nenhum.

Depois de editar qualquer arquivo do contexto: `python aidw.py install` e um chat novo.

```text
contexts/<nome>/
├── context.toml     tudo o que vem abaixo
├── agents/          regras por papel: orchestrator.md, coder.md, reviewer.md…
├── policies/        regras para todos; o frontmatter `roles: coder, orchestrator` restringe uma
├── shared/          guias usados por vários papéis
├── reference/       lidos só quando o assunto aparece
├── skills/ · tools/ skills e scripts do time, como um validador de SQL só de leitura
├── conhecimento/    base de conhecimento
└── demandas/        estado das demandas (ignorado pelo Git)
```

## `context.toml`

Só a identidade é obrigatória.

```toml
name = "meu-time"
description = "Empresa X — time de Pagamentos"
language = "pt-BR"                           # idioma de planos, revisões e notas
state_dir = "contexts/meu-time/demandas"
additional_dirs = ["C:/Repos"]
required_env = ["BOARD_TOKEN"]               # o doctor confere se existe, nunca o valor
required_mcp = ["board"]

[mcp.board]
add = "claude mcp add --scope user board -- npx -y @empresa/board-mcp"

[worktree]
branch_prefix = "feature/"
link = ["packages", "node_modules"]          # pastas fora do Git, ligadas a cada worktree

[environments]
order = ["DEV", "QA", "HML", "PROD"]         # do mais distante ao mais próximo da produção
test = "DEV"
explore = ["DEV", "QA"]                      # onde o explorer pode ler

[permissions]                                # deny > ask > allow; sintaxe do Claude Code
allow = ["Bash(dotnet build *)"]
git_ask = ["commit", "push", "merge", "rebase", "reset", "checkout"]
ask = ["Bash(sqlcmd *)"]
deny = []

[privacy]
terms = ["NomeDaEmpresa"]                    # nunca pode aparecer no repositório do AiDW

[mods]
panel = true
```

### Sistemas

A parte que mais compensa: comandos exatos, com saída curta.

```toml
[systems.payments-api]
name = "Payments API"
repos = ["C:/Repos/Payments"]
stack = ".NET 8"
base = "develop"                             # branch em que as notas de conhecimento são conferidas
depends_on = ["customers-api"]
build = "dotnet build '<repo>' -v q -clp:ErrorsOnly"
test = "dotnet test '<repo>' -v q --nologo"
verify = "dotnet test '<repo>/tests/EndToEnd' -v q --nologo"
run = "dotnet run --project '<repo>/src/Api'"
worktree_link = ["../Shared"]                # pastas vizinhas usadas por caminho relativo
notes = ["O que todo agente precisa saber ao mexer neste sistema."]
```

`<repo>` vira o worktree da demanda. O `aidw.py verify` roda `build`, `test` e `verify`: cada um precisa terminar sozinho,
sair com 0 só quando passou e nunca tocar em produção. Eles só têm comandos: uma observação como "sem testes
automatizados" vai em `notes`. Um comando com outra parte a preencher, como `<projeto>`, não é executado: o `verify` o
lista para ser rodado à mão, e ele não bloqueia o commit.

### O que cada agente recebe

```toml
[agents.coder]
include = ["shared/guia-do-time.md", "agents/coder.md"]    # sempre no prompt: mantenha curto
skills = ["attach-file"]
disallowed_tools = ["mcp__board__comment"]
reference = [
    { path = "reference/banco.md", when = "criar ou alterar tabela ou script SQL" },
]
```

Os papéis são `orchestrator`, `explorer`, `coder` e `reviewer`. O `include` é pago em toda execução; o `reference`, só quando
o `when` acontece, então escreva o `when` como um gatilho concreto. Nos textos do contexto, `{{context}}` e `{{root}}` são as
pastas e `{{agent:coder}}` é o nome do agente.

Um sistema pode ter `PRODUCT.md`, `DESIGN.md` e `SECURITY.md` em seu `docs/` ou em `shared/<sistema>/`, só com fatos
confirmados (modelos em `orchestrator/templates/`). O chat aponta para eles quando importam.

### Etapas fora do AiDW

```toml
[[workflows.external_steps]]
step = "UX_VALIDATION"
name = "Validação de UX"
before = "PR"                                # PR, CODE_REVIEW ou QA_TEST
who = "UX"
when = "a demanda muda uma tela"
```

### Upstream

Quando o contexto resume outro repositório, registre o commit que ele reflete. O AiDW avisa quando ficar para trás.

```toml
[upstream.guia-de-codigo]
repo = "C:/Repos/GuiaDeCodigo"
synced = "<hash>"
covers = ["shared/guia-do-time.md"]
```

## Base de conhecimento

Notas em Markdown ligadas por `[[nome]]`, que abrem no Obsidian. Ligue com:

```toml
[knowledge]
dir = "conhecimento"
```

| Pasta | Uma nota por |
|---|---|
| `sistemas/` | sistema, com o nome da chave no `context.toml` |
| `componentes/` | biblioteca compartilhada |
| `integracoes/` | contrato entre dois lados |
| `conceitos/` · `normas/` | termo do domínio · lei ou norma |
| `ambiente/` | como operar um ambiente |
| `decisoes/` | decisão duradoura, com autor e data |
| `demandas/` | demanda fechada |

- **Como cresce:** os agentes apontam fatos provados, e o `/aidw:done` os escreve. Cada fato mora em uma nota; as outras
  apontam para ela. O `README.md` da base tem o formato.
- **Como é usada:** o chat faz uma busca no início de cada demanda. `/aidw knowledge <assunto>` pergunta direto a ela.
- **Como continua verdadeira:** o `kb stamp` liga a nota aos arquivos que a provam, o `kb stale` lista as notas cujo código
  mudou e `/aidw knowledge review` confere. Quando a nota e o código discordam, vale o código.
- **Ela descreve, não manda.** Regras do time vão em `shared/` ou `policies/`. Nunca escreva um segredo em uma nota.
