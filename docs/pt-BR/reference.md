# Referência

[English](../reference.md)

Todo comando tem `--help`; a maioria aceita `--json`.

## Comandos

| Comando | O que faz |
|---|---|
| `setup` · `configure` | Pré-requisitos e assistente · só o assistente |
| `install` · `uninstall` | Coloca o AiDW no Claude Code · remove só o que o `install` adicionou. `--dry-run` mostra antes |
| `doctor` · `status` | Confere tudo sem mudar nada · visão rápida de demandas, worktrees e pendências |
| `demand list --active` · `demand show <id>` | Demandas abertas, por quem está com a vez · o estado de uma |
| `demand set <id> --step <ETAPA> --note "…"` | Registra etapa, status (`active`, `paused`, `done`, `dropped`), resumo, PR e dúvidas abertas |
| `verify <demanda>` | Roda build e testes, e prova o código atual |
| `worktree create` · `list` · `inspect` · `remove` | Os worktrees da demanda. O `remove` recusa mudança não publicada |
| `worktree cleanup --closed --older-than 14 --dry-run` | Mostra as demandas fechadas que limparia; rode sem `--dry-run` para limpar |
| `kb search <palavras>` · `kb show <nota>` | Acha e lê notas de conhecimento |
| `kb check` · `kb stale` | Notas quebradas ou incompletas · notas cujo código mudou |
| `context list` · `check` · `use <nome>` · `create <nome>` | Os contextos. No chat: `/aidw context …` |
| `providers` | Só no T3 Code: quem faz cada função |
| `route --role <papel>` · `models` | O modelo que uma delegação usaria · o modelo mais novo de cada família |

`--context <nome>` roda um comando em outro contexto, e `--context nc` em nenhum. No chat, `/aidw go -acme 1234` e
`/aidw go -NC 1234` fazem o mesmo para uma demanda.

No Claude Code: `/strip`, `/panel`, `/metrics` e `/review-tests` abrem ou ocultam as telas do AiDW.

## Configuração

| Camada | Onde | Para |
|---|---|---|
| Máquina | `aidw.config.toml` (não versionado) | o que é só seu |
| Contexto | `contexts/<nome>/` | o que o time todo segue |
| Núcleo | este repositório | o que vale para qualquer time |

Depois de mudar qualquer uma: `python aidw.py install` e um chat novo.

```toml
[ui]
language = "pt-BR"               # idioma do chat e dos painéis: "en", "pt-BR"…

[workspace]
project_dirs = ["C:/Repos"]      # seus repositórios

[worktree]
root = "C:/wt"                   # curto e fora de qualquer repositório

[verify]
commit_gate = true               # o commit exige um `verify` aprovado

[mcp]
enabled = ["playwright", "chrome-devtools", "figma", "context7"]   # chaves de config/mcp.toml

[policies]
ask = ["Bash(npm publish *)"]    # sempre pergunta; `deny` substitui a lista padrão de comandos bloqueados

[agents.coder]
name = "Dev"                     # nome opcional; também `enabled = false`
```

Arquivos do núcleo: `orchestrator/config/routing.toml` (o modelo de cada agente), `config/models.toml` (modelos) e
`config/mcp.toml` (servidores MCP).

## Segurança

**O modelo nunca é a última barreira.** O que é arriscado é barrado por mecanismos que ele não controla:

- **Permissões** em `~/.claude/settings.json`: force push, `reset --hard`, `clean -f` e leitura de `.env` são bloqueados; o
  que o seu time marcar, em geral commit, push e escrita em SQL, pergunta a você.
- **Worktrees:** um hook impede os agentes de editar sua cópia de trabalho enquanto a demanda tem worktree.
- **Trava de commit:** sem `verify` aprovado, sem commit ([guia](guide.md#verify)).
- **Agentes só de leitura:** no T3, o AiDW compara o worktree antes e depois deles e para se algo mudou.
- **Segredos:** escondidos nos resultados das ferramentas antes de chegar ao chat. Nunca escreva um em nota, plano ou card.
- **Termos privados:** `[privacy] terms` de um contexto faz o `doctor` falhar se o nome da empresa vazar neste repositório.

O `install` libera sem perguntar só os comandos de rotina do `aidw.py` e o que o contexto lista em `allow`.

## Problemas comuns

Comece pelo `doctor`: ele diz o que corrigir. O `setup` pode rodar de novo a qualquer momento.

| Sintoma | Solução |
|---|---|
| O `/aidw` não aparece, ou uma mudança não fez efeito | `python aidw.py install` e um **chat novo** |
| Commit recusado: sem verificação aprovada | `python aidw.py verify <demanda>`; corrija o que falhar e faça o commit de novo |
| O `verify` diz `unverified` | O sistema não tem `build`, `test` ou `verify` no `context.toml` |
| O build falha só no worktree | Falta uma dependência fora do Git: `[worktree] link` ou o `worktree_link` do sistema |
| Delegação negada com `AiDW (delegation lock)` | A mensagem diz o que está errado; em geral, faltou rodar o `route` |
| O `worktree remove` recusa | Há mudança ou commit não publicado: publique ou descarte |
| O painel de diff está vazio com vários repositórios | `/aidw diff` |
| A faixa não aparece | `/strip`, ou o chat não está em uma demanda |
| O `install` diz que um arquivo mudou fora do AiDW | Leve a edição para a origem, ou use `--force` |
| `privacy: … contains sensitive context term` | Use um nome genérico nesse arquivo |
