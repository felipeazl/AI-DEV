# Contextos

Esta página explica o que é um contexto, cada configuração do `context.toml`, como funcionam as políticas e a base de
conhecimento, e como criar, ativar e conferir um contexto.

O núcleo do AiDW sabe **como** trabalhar: o fluxo, os papéis, as proteções. Ele não sabe **onde**: quais são os seus
sistemas, como cada um compila, o que o time considera código bom, o que exige aprovação. Isso é o **contexto**: o
pacote de regras de uma empresa ou time, guardado num **repositório Git privado** em `contexts/<nome>/`.

O contexto não muda o nome de nada. Os comandos, os agentes e o fluxo são os mesmos; o que muda é a qualidade da
entrega, porque cada agente já recebe o que o time sabe.

## Por que vale a pena

- **Menos exploração:** o agente já sabe onde cada sistema mora, a stack e o comando de build pronto.
- **Menos retrabalho:** as convenções do time chegam ao coder e ao reviewer; o reviewer cobra o guia do time, não a
  opinião do modelo.
- **Mais segurança:** as permissões e os validadores do time valem para todos os agentes.
- **Aprende com o uso:** o `/aidw:done` grava no contexto o que cada demanda descobriu.

## Estrutura

```text
contexts/<nome>/
├── context.toml      sistemas, permissões, worktree, MCPs, idioma e o que cada agente recebe
├── agents/           regras por papel (orchestrator.md, coder.md, reviewer.md…)
├── policies/         políticas do time (aprovações, ambientes, segredos, escopo)
├── shared/           guias usados por vários agentes (ex.: o guia de código do time)
├── reference/        referências lidas só quando o tema aparece
├── skills/           skills próprias do time
├── tools/            validadores e wrappers (SQL só leitura, build filtrado)
├── workflows/        opcional: workflows que substituem ou somam aos do núcleo
├── routing.toml      opcional: sobreposições das regras e das exceções de effort do núcleo
├── conhecimento/     base de conhecimento: notas ligadas por [[links]]
├── .obsidian/        o vault do Obsidian é a pasta do contexto (grafo e pastas excluídas versionados)
└── demandas/         estado das demandas (ignorado pelo Git do contexto)
```

O `context create` monta essa estrutura. A pasta da base (`conhecimento/`) e a de estado (`demandas/`) são o padrão; as
duas são configuráveis. O repositório do contexto é **separado** do AiDW: o `.gitignore` do AiDW ignora `contexts/`, e
o `doctor` e o `context check` dão erro se isso deixar de valer. Assim o núcleo pode ser público ou compartilhado entre
empresas, e as regras de cada uma ficam privadas.

## `context.toml`

Toda seção é opcional, menos a identificação. Num relance:

| Seção | O que define |
|---|---|
| [identificação, idioma e pastas](#identificação-idioma-e-pastas) | nome, idioma, onde ficam as demandas, pastas extras, variáveis e MCPs obrigatórios |
| [`[mcp.<nome>]`](#mcps-do-time) | o comando que registra cada servidor MCP de que o time precisa |
| [`[worktree]`](#worktree) | prefixo da branch e as pastas ligadas em cada worktree |
| [`[environments]`](#ambientes) | ordem dos ambientes, onde os testes rodam, onde o explorador lê |
| [`[permissions]`](#permissões) | o que roda sem perguntar, o que sempre pergunta, o que é bloqueado |
| [`[execution]`](#provedores) | quais provedores de CLI do Claude Code o contexto permite |
| [`[systems.<chave>]`](#sistemas) | cada sistema: repositórios, stack, comandos de build, teste, execução e verificação, dependências |
| [`[workflows]`](#workflows-por-tipo-de-card) | qual workflow cada tipo de card usa, e as [etapas de fora](#etapas-de-fora) |
| [`[mods]`](#painéis) | desliga os painéis |
| [`[agents.<papel>]`](#o-que-cada-agente-recebe) | o que cada agente sempre lê, lê sob demanda, pode ou não pode usar |
| [`[knowledge]`](#base-de-conhecimento) | a pasta da base de conhecimento |
| [`[upstream.<nome>]`](#upstream) | um repositório de fora que o contexto resume, para saber quando ele mudou |
| [`[privacy]`](#trava-de-privacidade) | termos sensíveis do contexto que nunca devem aparecer em arquivos versionados do AiDW |

Depois de editar o `context.toml` (ou qualquer arquivo do contexto), rode `python aidw.py install` e abra um chat novo.

### Identificação, idioma e pastas

```toml
name = "meu-time"
description = "Empresa X — Time de Pagamentos"
language = "pt-BR"                           # conteúdo do contexto e dos artefatos da demanda (tag BCP-47,
                                             # ex.: "en", "pt-BR"); sem ele, vale o [ui] language do AiDW

state_dir = "contexts/meu-time/demandas"     # onde ficam as pastas das demandas (relativo à raiz do AiDW)
additional_dirs = ["C:/Repos", "C:/Legado"]  # pastas que o chat e os agentes podem usar com este contexto

required_env = ["BOARD_TOKEN"]               # o doctor confere se existem (nunca o valor)
required_mcp = ["board"]                     # o doctor confere se estão registrados

[env]
MCP_TIMEOUT = "60000"                        # variáveis passadas às sessões
```

Os nomes de arquivo são sempre em inglês; o `language` muda só o que vai escrito dentro deles
([configuration.md](configuration.md#idioma)).

### MCPs do time

```toml
[mcp.board]
add = "claude mcp add --scope user board -- npx -y @empresa/board-mcp"
add_codex = "codex mcp add board -- npx -y @empresa/board-mcp"
```

O `doctor` mostra o comando quando o servidor não está registrado, e o `setup` oferece rodar.

### Worktree

Cada demanda que muda código ganha o próprio git worktree ([demands-and-worktrees.md](demands-and-worktrees.md)).

```toml
[worktree]
branch_prefix = "feature/"                   # branch <prefixo><número>-<slug>; padrão "aidw/"
link = ["packages", "node_modules"]          # pastas que o git não versiona, ligadas no worktree (este é o padrão)
```

As pastas de `link` entram por **junction** (um link de pasta do Windows): o worktree usa o `packages/` ou o
`node_modules/` do working copy principal em vez de restaurar tudo de novo.

### Ambientes

```toml
[environments]
order = ["DEV", "QA", "HML", "PROD"]   # do mais longe ao mais perto de produção
test = "DEV"                           # onde o qa testa por padrão
test_fallback = "QA"                   # só para o passo que o padrão não prova; você aprova, só para aquela demanda
explore = ["DEV", "QA"]                # o explorador consulta todos; se divergirem: mais dados, depois mais perto de produção
```

O `test`, o `test_fallback` e cada item do `explore` precisam estar no `order`. Todo agente recebe essas linhas na seção
*Runtime* do seu prompt. Em quais ambientes uma escrita pode mexer continua sendo decidido pelas políticas.

### Permissões

```toml
[permissions]
allow = [                                    # rodam sem perguntar
    "Bash(git *)",
    'PowerShell({{context}}\tools\sql-leitura.ps1 *)',
    "Bash(dotnet build *)",
]
git_ask = ["commit", "push", "merge", "rebase", "reset", "checkout", "switch", "branch -D"]
ask = ["Bash(sqlcmd *)"]                     # sempre pedem OK
deny = []                                    # bloqueados sempre
```

- Precedência: **deny > ask > allow**.
- O `git_ask` gera as regras para `git <sub>` e `git -C <pasta> <sub>`, no Bash e no PowerShell.
- A sintaxe é a do Claude Code e as regras valem no Claude Code. O Codex mantém as próprias permissões e regras de sandbox.
- O `install` também libera sem pergunta os comandos de rotina do `aidw.py` (inclusive `delegate`); o que continua pedindo está em [security.md](security.md#o-que-o-install-libera-sem-pergunta).

### Provedores

```toml
[execution]
providers = ["claude", "opencode", "codex", "antigravity"]   # padrão: todos
```

Restringe quais provedores de CLI podem ser ligados no Claude Code ([commands.md](commands.md#provedores-no-claude-code)). Um provedor fora da lista aparece como bloqueado em `providers` e no painel Provedores, não pode ser ligado e não é usado pelo `route`; `claude` está sempre ligado. Os nomes são públicos: `claude`, `opencode`, `codex` e `antigravity`.

### Sistemas

```toml
[systems.pagamentos-api]
name = "API de Pagamentos"
repos = ["C:/Repos/Pagamentos"]
stack = ".NET 8, Clean Architecture"
base = "desenvolvimento"                     # opcional: a branch com que as notas da base são conferidas
depends_on = ["clientes-api"]                # o plano inspeciona esses contratos antes de planejar
build = "dotnet build '<repo>' -v q -clp:ErrorsOnly"
test = "dotnet test '<repo>' -v q --nologo"
run = "dotnet run --project '<repo>/Api'"    # inicia a aplicação localmente
verify = "python '<repo>/scripts/verificar.py'"   # prova a mudança de ponta a ponta
worktree_link = ["../Compartilhado"]         # pastas vizinhas que o código alcança por caminho relativo
notes = [
    "Fatos verificados que todo agente precisa sempre que mexe no sistema: ordem de build, bloqueios de ambiente.",
]
```

- `<repo>` é trocado pelo worktree da demanda.
- **Comandos de build e teste prontos e com saída filtrada** estão entre as maiores economias: o agente não procura
  ferramenta de build nem lê mil linhas de log.
- `run` inicia a aplicação localmente; `verify` é o comando que prova a mudança de ponta a ponta: **um comando, termina
  sozinho, sai com 0 só se passou, saída curta, não toca produção nem dado real e compara com uma referência
  confiável**. Os dois são opcionais e aparecem como `Run:` e `Verify:` na seção *Systems* do prompt; sem eles nada muda.
- Com `Verify`, o Dev roda o comando depois do build e dos testes, antes de entregar; se falhar, corrige o código e
  nunca enfraquece a referência (referência errada → `implementation_has_open_questions`). O resultado vai em
  `validation.verify` (`passed | failed | skipped`; campo opcional, `skipped` exige motivo em `notes` e `failed` recusa
  o `implementation_complete`). O revisor recebe esse resultado na tarefa, trata mudança na referência como ponto de
  atenção e `skipped` sem motivo aceitável como achado ([agents.md](agents.md#o-que-cada-um-faz)).
- `base` é a branch que o `kb stamp` e o `kb stale` leem (`origin/<base>`; sem ela, a branch local). Sem o campo, vale
  a branch padrão do remoto (`origin/HEAD`), que pode ser antiga. Com vários repositórios, use uma branch para todos ou
  uma tabela por pasta: `base = { Pagamentos = "desenvolvimento", Compartilhado = "main" }` (pasta fora da tabela usa o
  padrão).
- O `depends_on` precisa citar outras chaves de `[systems]`; senão o `install` avisa.
- `worktree_link`: veja [pastas vizinhas](demands-and-worktrees.md#pastas-vizinhas-worktree_link).
- `notes` ficam para o que **todo** agente precisa sempre que mexe no sistema. Como o sistema funciona, contratos e
  armadilhas do código vão para a [base de conhecimento](#base-de-conhecimento), que o agente lê quando o sistema entra
  na tarefa.

### Modelos do produto, do desenho e da segurança

O contexto (ou o próprio repositório do produto) pode guardar três documentos que dizem o que o código não diz sozinho:
`PRODUCT.md` (para quem é, o que resolve, o que deliberadamente não faz, o que não pode quebrar), `DESIGN.md` (padrões
e escolhas em vigor com o porquê, onde fica cada coisa, o que evitar) e `SECURITY.md` (quem acessa e de onde, dados
sensíveis, ameaças reais, o que não é ameaça ali e controles que já existem, com linhas numeradas `S1`, `S2`…).

- **Onde ficam:** em `docs/` do repositório do produto, quando o time versiona ali; senão em
  `shared/<chave-do-sistema>/` do contexto. Havendo os dois, vale o do produto.
- **De onde vêm:** o `/aidw context create` os gera a partir das respostas sobre usuários, ataques e limites do produto,
  usando os modelos de `orchestrator/templates/`; só entra fato confirmado pelo time ou verificado no código.
- **Quem lê:** o orquestrador cita os **caminhos** nas tarefas do planner e do reviewer, nunca o conteúdo. O planner lê
  antes de desenhar e o plano aponta a linha que limita a solução. O reviewer lê `SECURITY.md` primeiro como modelo de
  ameaça: achado de segurança `CRITICO` cita a linha `S<n>` que o torna real, o que o modelo diz não ser ameaça nunca é
  `CRITICO`, e sem modelo o achado diz `no threat model`.

### Workflows por tipo de card

```toml
[workflows]
by_type = { "User Story" = "development", "Bug" = "development" }
notes = ["Uma linha que o orquestrador lê junto da tabela de workflows."]
```

Um arquivo em `contexts/<nome>/workflows/<nome>.yaml` substitui o workflow do núcleo com o mesmo nome, ou acrescenta um
novo.

### Etapas de fora

O núcleo tem duas etapas em que a demanda fica com outras pessoas: `CODE_REVIEW` (o time revisa a PR) e `QA_TEST` (a QA
testa). O contexto pode acrescentar outras antes delas ou antes da PR, por exemplo uma validação de UX:

```toml
[[workflows.external_steps]]
step = "UX_VALIDATION"            # MAIÚSCULAS_COM_SUBLINHADO; vira valor do `demand set --step`
name = "Validação UX"             # o nome na barra de progresso do painel (obrigatório)
before = "PR"                     # PR, CODE_REVIEW ou QA_TEST
who = "UX"                        # aparece como "com UX" na etiqueta de situação
when = "quando a demanda passa por ela e o que acontece antes e depois"   # vai para o orquestrador (obrigatório)
```

- O `install` confere a declaração (nome de etapa novo, `before` válido, `name` e `when` preenchidos) e põe a etapa na
  seção *Workflows* do orquestrador e no `runtime.json`.
- Como `CODE_REVIEW` e `QA_TEST`, só você move a demanda para dentro ou para fora dela. Um ajuste pedido ali é tratado
  como correção (o caminho curto: sem plano novo, revisão só da mudança).
- A barra de progresso só mostra a etapa na demanda que passa por ela: marcada com
  `demand set <id> --extra-step UX_VALIDATION` (o orquestrador marca quando o plano diz) ou que já está nela.

### Painéis

```toml
[mods]
panel = false                     # desliga os painéis do aidw-mods e os botões da faixa (padrão: ligado)
```

Os painéis ficam ligados em todo contexto; cada aba só aparece quando há o dado dela. Com `panel = false`, o contexto
fica com a faixa e o resto dos mods ([mods.md](mods.md#quando-ficam-ligados)).

Não há escala de voto para declarar: na revisão de PR a pergunta é só "Aprovar a PR?" (manual, sim, não); como aprovar
na sua ferramenta fica na referência de revisão de PR do contexto. Um `[[mods.votes]]` que sobrou só gera um aviso.

### O que cada agente recebe

```toml
[agents.coder]
include = ["shared/guia-time.md", "agents/coder.md"]       # entra SEMPRE no prompt do agente
skills = ["anexar-arquivo"]                                # skills do contexto liberadas para ele
preload = []                                               # skills do contexto pré-carregadas
disallowed_tools = ["mcp__board__comment"]                 # ferramentas bloqueadas para ele
systems = "full"                                           # quanto de [systems] ele recebe: full | short | none
reference = [                                              # lidas SÓ quando o tema aparece
    { path = "reference/templates.md", when = "criar Repository/Service/Controller do zero" },
    { path = "reference/banco.md", when = "criar ou alterar tabela ou script SQL" },
]

[agents.orchestrator]
include = ["agents/orchestrator.md"]                       # entra no orquestrador (a skill `aidw`)
reference = [
    { path = "reference/validacao-ux.md", when = "o plano diz `Validação UX: sim`" },
]
```

Os papéis são `orchestrator`, `explorer`, `planner`, `coder`, `reviewer`, `qa` e `documenter`. Um arquivo de `include`
ou `reference` que não existe é erro no `install`.

`systems`: `full` é a tabela `[systems]` inteira, com build, teste e notas; `short` é uma linha por sistema (repos,
depende de, nota de conhecimento); `none` tira a seção. O padrão é `full` no explorador, no planejador e no codificador
e `short` nos demais.

#### `include` × `reference`

É a decisão de custo mais importante de um contexto:

| | `include` | `reference` |
|---|---|---|
| No prompt | **sempre**, inteiro | só uma linha com o caminho e o `when` |
| Custo | em toda delegação daquele papel | só quando o tema aparece |
| Use para | regras curtas que valem em toda tarefa | guias longos, templates, documentação de API |

Escreva o `when` como um gatilho concreto ("criar ou alterar endpoint"), não um assunto ("API").

### Variáveis

- Nas strings do `context.toml` e nos `.md` do contexto: `{{context}}` é a pasta do contexto e `{{root}}` a raiz do
  AiDW.
- Nos `.md`: `{{agent:<papel>}}` vira o nome configurado do agente (ex.: `{{agent:reviewer}}` → `reviewer`), para o
  texto continuar certo quando alguém renomeia um agente. Um papel desconhecido é erro.

### Upstream

Quando o contexto resume um repositório de fora (ex.: o guia de código do time), registre o commit que ele reflete:

```toml
[upstream.guia-codigo]
repo = "C:/Repos/GuiaCodigo"
synced = "<hash>"                     # git -C <repo> log -1 --format=%H
covers = ["reference/guia/", "shared/guia-time.md"]
branch = "main"                       # opcional: compara com origin/<branch>; padrão: a branch rastreada do checkout
```

O `python aidw.py context check --upstream` faz o fetch de cada upstream e avisa quando:

- o remoto tem commits depois do `synced`: as cópias do contexto ficaram para trás. Reconfira o que o `covers` lista e
  atualize o `synced`.
- o checkout local está atrás do remoto: quem lê os arquivos dele lê regra velha. Faça o pull.

O orquestrador roda no início de todo workflow; o `doctor` e o `context check` fazem a mesma conferência.

### Trava de privacidade

```toml
[privacy]
terms = ["NomeDaEmpresa", "SistemaInterno"]   # palavras ou identificadores restritos a este contexto
ignore = []                                   # opcional: caminhos relativos no AiDW isentos da varredura
```

Quando o contexto define `[privacy] terms`, `python aidw.py doctor`, `python aidw.py context check` e
`python tests/run.py` varrem todos os arquivos versionados do AiDW (fora de `contexts/`) e falham se algum termo
aparecer. Termos alfanuméricos curtos (até 4 caracteres) casam em limites de palavra para evitar falsos positivos;
termos maiores casam em qualquer trecho (sem diferenciar maiúsculas/minúsculas).

## Políticas

Um `.md` em `policies/` vale para o orquestrador e para todos os agentes. Duas chaves opcionais do frontmatter
restringem:

- `roles`: só esses papéis recebem. Cada agente paga cada política que recebe em toda execução, então dê a política só
  a quem age sobre ela.
- `orchestrator_when`: o orquestrador lê a política só naquele momento, em vez de sempre (os agentes de `roles`
  continuam recebendo inteira).

```markdown
---
roles: documenter, orchestrator
orchestrator_when: a etapa PR (commit, push e o comentário de pendências)
---

# Policy — Cards no board
...
```

As políticas do contexto **somam** às do núcleo, em `orchestrator/policies/`: git (codificador e orquestrador), banco e
produção (explorador, codificador, qa e orquestrador), segredos e permissões (todos).

Uma política diz o que fazer; a permissão do CLI ([`[permissions]`](#permissões)) garante. Para uma regra que não pode
falhar, use as duas.

## Base de conhecimento

O que as demandas aprenderam sobre os sistemas, em notas Markdown ligadas por `[[links]]`. Liga-se no `context.toml`:

```toml
[knowledge]
dir = "conhecimento"      # relativo à pasta do contexto
```

A **pasta do contexto** abre como **vault no Obsidian**, com a visão em grafo: as notas aparecem junto das políticas,
dos agentes e dos guias, e podem citá-los por `[[nome]]`.

A regra que vale mais: **cada fato mora numa nota só**; quem precisa dele aponta com `[[nome-da-nota]]`. As notas têm
frontmatter (`tipo`, `resumo`, `sistemas`, `fontes`, `atualizado`, nas notas técnicas `palavras-chave` — os
identificadores e sinônimos que a busca pesa como o título — e, opcional, `codigo` — as referências
`Repo:caminho#hash` dos 1 a 5 arquivos de código que sustentam o fato, gravadas por `kb stamp`; com `codigo`, a nota é
cobrada quando o código muda, não pelos 180 dias) e moram na pasta do tipo. Os nomes de pasta e de chave são
fixos:

| Pasta | `tipo` | Uma nota por |
|---|---|---|
| `sistemas/` | `sistema` | sistema do `context.toml` — o nome do arquivo é a chave (`[systems.payments-api]` → `sistemas/payments-api.md`) |
| `componentes/` | `componente` | biblioteca ou projeto compartilhado |
| `integracoes/` | `integracao` | contrato entre dois lados: endpoint, SOAP, enum, evento, configuração compartilhada, serviço externo |
| `conceitos/` | `conceito` | termo do domínio; `evitar:` lista os termos que não se usam (vira o glossário do índice) |
| `normas/` | `norma` | lei, norma ou padrão que o domínio segue: versão vigente, o que exige, qual sistema cumpre |
| `ambiente/` | `ambiente` | como operar: hosts, autenticação, banco, receitas |
| `decisoes/` | `decisao` | decisão durável, com autor e data |
| `demandas/` | `demanda` | demanda fechada — desenvolvimento, revisão de PR ou levantamento |

O `README.md` da pasta traz as convenções do time; o `index.md` é gerado (`python aidw.py kb index`).

**Como o AiDW usa:**

- A seção *Systems* do prompt de cada agente aponta a nota do sistema (`Knowledge:`), e a seção *Runtime* ensina o
  `kb show` e o `kb search`. Os agentes leem a nota antes do código; quando o código discorda, vale o código, e a
  diferença volta no relatório.
- O orquestrador consulta a base no começo, passa os caminhos nas tarefas e guarda no `learnings-<id>.md` o que foi
  verificado durante a demanda ([workflow.md](workflow.md#a-base-de-conhecimento-no-fluxo)).
- O `/aidw:done` cria a nota da demanda e atualiza as notas que ela tocou, sem duplicar.
- O `/aidw knowledge <tema>` responde o que a base sabe, fora de uma demanda.
- O `kb stamp <nota> <repo:caminho>…` grava `codigo` com o hash do conteúdo na branch base (`base` do sistema); o hash nunca é escrito à
  mão, e arquivo ainda sem merge na base faz o carimbo falhar (a nota fica sem `codigo`). Quando dois
  repositórios têm a mesma pasta, use `PastaDeCima/Repo:caminho`. O `kb stale` lista as notas
  cujo código mudou, sumiu ou mudou há pouco e pode estar sem merge (`unmerged`), com `unknown` num grupo à parte; o
  `kb affected --demand <id>` lista as notas que citam arquivos alterados pela demanda. O `/aidw:done` e o
  `/aidw kb-review` revisam primeiro essas notas.
- O `kb search` devolve resultado parcial quando nenhuma nota tem todas as palavras e o termo tem duas ou mais: as
  notas com mais palavras aparecem marcadas, com as que faltaram. O `kb collect` mascara segredos reconhecíveis (senha,
  token, CPF…) no que junta para o `/aidw:done` e informa quantos por arquivo; é ajuda, não garantia — segredo não se
  escreve em artefato nem em nota.
- O `kb check` (que o `context check` também roda) aponta link quebrado, nome repetido, frontmatter faltando, sistema
  desconhecido, sistema sem nota, nota órfã e texto com cara de segredo ou de documento pessoal; nota com `codigo`
  válido não recebe o aviso dos 180 dias e `codigo` malformado é erro; avisa nota com mais de 150 linhas e nota sem
  conferência há mais de 6 meses.

**Rotina semanal:** `orchestrator/routines/kb-weekly.md` é um modelo só leitura para uma tarefa agendada do app
desktop: copie o texto para a tarefa, trocando `<aidw>` pela pasta do AiDW. O `install` não agenda nada. Numa máquina
com o contexto e os repositórios, ela roda `kb check`, `kb stale --json` e `context check --upstream` e devolve até 15
notas a reconferir, por prioridade, com o motivo; não altera nota, código, board nem Git.

**A base descreve, a regra decide.** Uma nota registra como o código é hoje, inclusive o legado fora do padrão: é fato,
não regra. Que padrão o código novo segue quem decide é o guia do time e as políticas do contexto, nunca uma nota
sozinha. Convenção do time não entra na base (vai para `shared/` ou `policies/`).

Versione a configuração do Obsidian (`.obsidian/graph.json`, com as cores por tipo, e `app.json`, que exclui do grafo o
estado das demandas), não o layout de cada máquina.

## Criar um contexto

```text
/aidw context create
```

1. Pergunta o nome, a descrição, o idioma e os repositórios.
2. Analisa cada repositório em paralelo: stack, build e teste reais, dependências fora do Git, convenções, git e PR,
   integrações, ambientes, banco, riscos — sempre com evidência `arquivo:linha`.
3. Faz **no mínimo 10 perguntas**, com opções e recomendação tiradas da análise (o que pede aprovação, quais ambientes
   são permitidos, onde ficam as demandas, quais MCPs são obrigatórios…). Pergunta também quem usa o sistema e quem
   poderia atacá-lo, e o que o sistema deliberadamente não faz.
4. Gera o contexto — inclusive os modelos de produto, desenho e segurança preenchidos com o que foi confirmado —, cria
   o repositório Git próprio e roda o `context check`.
5. O commit e o push do repositório do contexto pedem o seu OK.

Pela linha de comando, só o esqueleto:
`python aidw.py context create <nome> --description "..." [--language <tag>] [--mcp a,b] [--env X,Y]`.

## Ativar, validar, listar

```text
/aidw context use <nome>                ← valida, faz dele o padrão, regenera; abra um chat novo
python aidw.py context check <nome>     ← build completo com o contexto, repositório próprio, pasta de estado exclusiva, kb check
python aidw.py context list             ← (ou /aidw context list)
```

Um contexto é o **padrão**: o usado quando você não pede outro. A pasta de estado de cada contexto é exclusiva: dois
contextos nunca dividem demandas.

## Um contexto por demanda

No Claude Code, uma opção logo antes ou logo depois do modo escolhe o contexto daquele chat e da demanda dele:

| Você escreve | O que acontece |
|---|---|
| `/aidw go <pedido>` | O contexto padrão |
| `/aidw go -acme <pedido>` | O contexto `acme` (maiúsculas não importam) |
| `/aidw go -NC <pedido>` | **Sem contexto**: a demanda fica em `state/<id>/`; nenhuma base de conhecimento é lida ou gravada, e o `/aidw:done` só fecha a demanda |
| `/aidw go -outro <pedido>`, que não existe | Nada é criado: ele pergunta se cria o contexto (e segue com o pedido nele), usa um existente ou segue com `-NC` |

- O **padrão nunca muda**, e chats em contextos diferentes rodam ao mesmo tempo. Só o `/aidw context use` muda o padrão.
- O `demand.json` guarda o contexto da demanda em `context` (`null` = nenhum). Retomar uma demanda usa o contexto dela, sem
  a opção; pedir outro é recusado, e uma demanda nunca é movida.
- `nc`, `none` e `no-context` são nomes reservados.

**Como funciona.** O plugin instalado não tem regra de contexto. O `install` grava um pacote por contexto em
`.aidw/contexts/<nome>/` (e em `no-context/`); o orquestrador lê o da sessão dele, e um hook `SubagentStart` entrega a
cada agente as regras do papel. Dos sistemas, só vão inteiros os que têm repositório na demanda; os outros são uma linha
com o caminho do arquivo. Um contexto com erro que não é o padrão fica fora do install, com aviso.

**Limites.**

- O `~/.claude/settings.json` é da máquina: as regras `allow` e o `env` do contexto **padrão** valem em todo chat,
  inclusive no `-NC`. O `ask`, o `deny` e as pastas são a soma de todos os contextos, então nenhuma proteção se perde.
- Um agente com mais de 9.000 caracteres de regras gasta uma leitura a mais ao começar.
- Codex, Antigravity e T3 como chat principal continuam no contexto padrão. Como provedores chamados pelo Claude Code,
  seguem o da demanda.

## Boas práticas

- **Fatos, não opiniões:** cada regra com o arquivo, o commit ou a decisão de onde veio. Sem exemplos inventados.
- **Curto no `include`, completo no `reference`.**
- **Comandos prontos:** build e teste exatos, com a saída já filtrada.
- **Uma regra de risco é permissão, não texto:** o que nunca pode acontecer vai em `deny`/`ask`.
- **Segredo não se escreve:** só o nome da variável. O `doctor` confere a presença, nunca o valor.
- **Deixe o contexto aprender:** rode `/aidw:done` no fim de cada tarefa.
- **Um fato, um lugar:** na base de conhecimento, ligue com `[[link]]` em vez de copiar.
