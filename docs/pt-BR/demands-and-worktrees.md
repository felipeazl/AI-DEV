# Demandas e worktrees

Toda demanda que muda código ganha **o próprio git worktree**: uma cópia de trabalho separada, numa branch própria,
ligada ao mesmo repositório. Os agentes trabalham ali; o seu working copy principal nunca é tocado. Pedidos só de
leitura não precisam de worktree.

## Por que worktree

- **Isolamento:** você continua trabalhando (ou com outra demanda aberta) no working copy enquanto o agente trabalha em
  outro lugar.
- **Várias demandas ao mesmo tempo:** cada uma no seu worktree, na sua branch.
- **Diff limpo:** o que o agente mudou é exatamente o diff do worktree contra a base.
- **Proteção:** um hook impede que um agente do AiDW edite o working copy principal de um repositório com worktree de
  demanda ativo.

## A pasta da demanda

```text
C:\wt\                                   ← [worktree] root
└── us-1234\                             ← a pasta da demanda: o chat fica aqui quando há mais de um repositório
    ├── App\                             ← worktree do back (branch feature/1234-ajuste-taxa)
    ├── App.Front\                       ← worktree do front (mesma demanda, mesma branch)
    └── Compartilhado\                   ← junction para uma pasta vizinha (worktree_link)
```

- Branch `<branch_prefix do contexto><número>-<slug>` (prefixo `aidw/` sem contexto), criada a partir da base que o
  plano define (por padrão a branch padrão do origin; pode ser a branch não mergeada de outra pessoa da qual a demanda
  depende).
- `packages/` e `node_modules/` entram por **junction** (um link de pasta do Windows) a partir do working copy
  principal (o `[worktree] link` do contexto muda a lista): o build roda sem restaurar tudo de novo.
- O registro fica em `state/worktrees.json`; os repositórios da demanda, no `demand.json` dela.

### Repositórios com o mesmo nome

Dois repositórios com o mesmo nome (ex.: `C:/Novos/Portal` e `C:/Legado/Portal`) não dividem a pasta: o segundo fica em
`<root>/<demanda>/<repo>.<pasta-mãe>`.

### Pastas vizinhas (`worktree_link`)

Código legado às vezes alcança outro repositório por caminho relativo (ex.: um HintPath
`..\..\Compartilhado\bin\x.dll`). Num worktree esse caminho não existiria. Por isso um sistema pode listar
`worktree_link = ["../Compartilhado"]` no `context.toml`:

- O `worktree create` cria, ao lado do worktree, uma junction com o mesmo caminho relativo, apontando para o que ele
  resolve a partir do working copy principal.
- Se a demanda também tem worktree desse repositório, ele já está ali, e o build usa a versão da demanda. Se a junction
  veio antes, ela vira o worktree quando ele é criado.
- O `remove` do último worktree da demanda tira as junctions, sem apagar nada através delas.
- Caminhos que sobem além da pasta da demanda (`../../Outra`) ficam na raiz, compartilhados.

Worktrees criados antes da pasta por demanda, em `<root>/<repo>/<demanda>`, continuam funcionando onde estão.

## Para onde o chat vai

| Situação | O chat vai para |
|---|---|
| Um repositório, app desktop do Claude | o worktree (`change_directory` do app; o painel de diff segue) |
| Vários repositórios, app desktop | a pasta da demanda |
| Sem worktree (só leitura, ou repositórios usados no lugar, como numa demanda importada), app desktop | a pasta de estado da demanda (`<state_dir>/<id>`), que toda demanda tem |
| Terminal do Claude | `EnterWorktree` com o id da demanda |
| T3 Code | a thread própria da demanda (seção *T3 Code*) |
| Codex | não muda de pasta: todo comando e toda tarefa usam o caminho absoluto do worktree |
| Chat já na pasta da demanda ou num worktree dela | fica onde está |
| Chat aberto na raiz do AiDW | entra no worktree da demanda (com vários, no primeiro criado) |
| Chat aberto em outro repositório | cria o worktree desse repositório para a mesma demanda |

Se o working copy principal tem alterações locais, o `worktree create` avisa e o orquestrador pergunta uma vez.

No app desktop, depois de mudar (ou quando o chat já abriu na pasta da demanda), o orquestrador também adiciona à sessão
a **pasta do contexto da demanda** (e a pasta de estado, quando ela fica fora do contexto) com o `request_directory` do app,
uma vez por sessão, para que o plano, o roteiro de testes e os relatórios abram no app. O `aidw open --demand` faz o
mesmo com `--add-dir`.

## T3 Code: uma thread por demanda

O painel de diff do T3 só mostra as worktrees que o próprio T3 cria para uma thread; por isso, no T3, uma demanda de
código (go, fix, pr-review) roda numa thread própria:

- **Projeto do contexto** (`aidw.py t3 project`, também rodado quando preciso): um projeto do T3 por contexto, com raiz
  na pasta simples `<raiz dos worktrees>/.t3-<contexto>` e os repositórios do contexto e a pasta de demandas
  (`demandas`) como pastas rastreadas. Todo `.md` que o orquestrador cita pelo caminho absoluto abre no T3. A raiz do
  repositório do contexto nunca é pasta rastreada (clicar nela faria o T3 criar um worktree do contexto).
- **Lançar:** `worktree t3-launch` imprime o JSON do `t3_thread_launch` (branch e base como no `worktree create`); o
  orquestrador lança, entrega o link da thread e para no chat original. `demand list` e `session bind` mostram
  `continue in <link>`.
- **Adotar:** na nova thread, `worktree adopt` registra as worktrees do T3 (layout `t3`), cria as junctions e grava o
  `demand.json`. Um repositório com outra base é reapontado enquanto está limpo. No pr-review, a PR entra como
  alterações pendentes em `review/pr-<n>` (commit e push bloqueados); com conflito, vale o worktree destacado da PR.
- **Migração de worktrees existentes.** `worktree t3-migrate` guarda as alterações sem commit e os arquivos não
  rastreados em `state/migrations/<id>/`, libera a branch e devolve as instruções de abertura. Antes de remover cada
  worktree antigo, `adopt` confere o índice do Git e os arquivos em disco nos dois worktrees.
  O backup guarda separadamente o que entrou no índice com `git add` (`staged.patch`) e as edições posteriores
  (`changes.patch`). Assim, um mesmo arquivo pode ter versões diferentes no índice e em disco. Resolva conflitos
  e entradas de `git add -N` antes de migrar. Evite editar os worktrees durante a migração.
  Se a verificação falhar, mantenha os dois worktrees e o backup. Revise as diferenças antes de retomar.
  Backups antigos sem a verificação separada do índice exigem revisão manual. O AiDW não apaga backups automaticamente.
- **Remoção:** `worktree remove` tira primeiro as junctions, depois o worktree e por fim as pastas vazias da tarefa.

Recomendado: aponte o *Worktree location* do T3 para a raiz de worktrees do AiDW, para as junctions de
`worktree_link` ficarem dentro dela.

## Ver o diff de cada repositório

O painel de diff do app mostra o repositório da pasta atual da sessão. Numa demanda com vários repositórios:

```text
/aidw diff            ← vai para o próximo repositório da demanda, em círculo
/aidw diff front      ← vai direto para um (pelo nome da pasta; um pedaço do nome basta)
/aidw diff exit       ← volta para a pasta da demanda
```

O chat, o contexto da conversa e o modo orquestrador continuam: você aponta algo no front, troca para o back, aponta
outra coisa, tudo na mesma sessão. O orquestrador também troca quando você pede ("mostra o diff do back").

- **App desktop:** usa o `change_directory` do app, e o painel segue.
- **Terminal:** `ExitWorktree` e `EnterWorktree` com `<demanda>/<pasta>`; `exit` volta para onde a sessão abriu.
- **T3 Code:** não precisa — a thread da demanda mostra no painel de diff todos os repositórios da pasta da tarefa.
- **Codex:** não disponível (não há como mudar a pasta da sessão).

Sem worktrees (repositórios usados no lugar), o `/aidw diff` percorre os `repos` do `demand.json` e o `exit` volta para
a pasta de estado da demanda. As pastas extras do app (o botão de pasta com +) liberam acesso a outra pasta, mas o
painel de diff não as mostra: use o `/aidw diff`.

## Abrir e retomar

```powershell
python aidw.py open --demand 1234                    # abre o Claude na demanda já chamando /aidw go
python aidw.py open --demand 1234 --repo App.Front   # num repositório; os outros entram por --add-dir
python aidw.py open --provider codex --demand 1234   # o Codex no worktree, com multi_agent_v2 e a pasta do AiDW
python aidw.py open --demand 1234 --no-orchestrate   # só abre, sem chamar o orquestrador
```

`1234` acha `us-1234`. No chat, `/aidw go` sem argumento numa pasta de worktree acha a demanda e continua da etapa
gravada.

## Consultar e limpar

```powershell
python aidw.py worktree list            # todos (pasta, branch, alterações, commits não publicados)
python aidw.py worktree inspect us-1234
python aidw.py worktree remove us-1234  # só com worktree limpo e commits publicados; a branch fica
python aidw.py worktree cleanup         # tira do registro o que sumiu do disco
python aidw.py worktree cleanup --closed --older-than 14 --dry-run   # prévia das encerradas há 14+ dias
python aidw.py worktree cleanup --closed --older-than 14             # remove com segurança as limpas e publicadas
python aidw.py worktree cleanup --prune-build --older-than 7         # apaga bin/ e obj/ ignorados pelo Git
python aidw.py status                   # inclui worktrees de demandas concluídas e órfãos
```

Apagar a branch é ação travada: peça ao orquestrador, que pede o seu OK.

## Worktree da PR de outra pessoa

Para revisar a PR que outra pessoa abriu (workflow `pr-review`):

```powershell
python aidw.py worktree create --repo C:\Repos\App --demand us-1234 --pr 5678
```

- Busca `refs/pull/<n>/merge` no `origin`: a PR já mesclada no destino, como ficaria depois do merge. Funciona no Azure
  Repos e no GitHub. Se a ref não existe, a PR é de outro repositório, já foi concluída ou tem conflito com o destino.
- Cria o worktree em `<root>/<demanda>/<repo>`, **destacado e sem branch**, com as junctions de dependências e as pastas
  vizinhas, e grava `diff-pr<n>-<repo>.patch` na pasta da demanda. No registro, `base` é o commit do destino, `source` a
  ponta da PR e `head` o merge.
- Rodar de novo depois que o autor atualiza a PR leva o worktree à versão nova (recusa se houver alteração local) e grava
  `diff-pr<n>-<repo>-r<N>.patch` só com o que mudou, nos arquivos da PR.
- Um repositório por demanda: a mesma demanda não pode ter a PR e uma branch de trabalho no mesmo repositório.
- O `worktree remove` tira as junctions antes e remove o worktree e a ref da PR; não há branch para manter.

## Estado da demanda

```powershell
python aidw.py demand list --active
python aidw.py demand show us-1234
python aidw.py demand set us-1234 --step REVIEW --status paused --note "esperando o QA"
python aidw.py demand set us-1234 --dead-end "tentei X: falhou porque Y" --open-question "confirmar Z com o time"
```

O `demand.json` guarda a etapa, o status (`active`, `paused`, `done`, `dropped`), o título, o resumo, a nota (onde parou), os
repositórios com as PRs, as Tasks, o laço de correção, as etapas de fora, os becos sem saída, as dúvidas abertas e o histórico das etapas. É o que permite fechar o chat e voltar depois. Todas as opções do
`demand set`: [commands.md](commands.md#dia-a-dia).

Os becos sem saída (`--dead-end`) e as dúvidas abertas (`--open-question`, fechadas com `--answered`) são listas de
`{"text", "at"}`, cada texto com até 300 caracteres e as 20 mais recentes, sem duplicar; `demand show` devolve
`dead_ends` e `open_questions`. O orquestrador registra um beco sem saída quando descarta um caminho e uma dúvida
quando ela fica para depois.

O `interruption.json`, ao lado do `demand.json`, é gravado pelo hook `StopFailure` quando uma sessão do Claude Code em
modo orquestrador é cortada por cota, cobrança ou erro do servidor (`at`, `session`, `provider`, `error`, `step`; nunca o
detalhe do erro nem a última mensagem). O `demand show` o devolve em `interruption`; um `demand set` bem-sucedido apaga
o arquivo. Na retomada, o orquestrador diz que a sessão anterior foi cortada e por quê e usa as duas listas, sem refazer
um beco sem saída sem um fato novo ([workflow.md](workflow.md#retomar)).
