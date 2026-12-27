# Segurança

O princípio: **o modelo nunca é a última barreira.** Uma instrução no prompt pode ser esquecida, mal interpretada ou
contornada por um texto no código ou num card. Por isso o que tem risco é bloqueado por mecanismos que o modelo não
controla.

## Camadas

Todas as camadas abaixo são do **Claude Code**. No Codex o AiDW instala só agentes e skills: sem regras, sem guard, e
valem só as aprovações e o sandbox do próprio Codex ([claude-and-codex.md](claude-and-codex.md)).

| Camada | Como funciona |
|---|---|
| **Regras globais do CLI** | O `install` grava no `~/.claude/settings.json`: `deny` para force push, `reset --hard`, `clean -f` e leitura de `.env` (o `[policies] deny` padrão); `ask` para o que o seu `[policies] ask` e o `ask`/`git_ask` do contexto listam (em geral commit, push, merge, rebase, checkout, SQL de escrita); `allow` só para a rotina (os comandos de rotina do `aidw.py` ([abaixo](#o-que-o-install-libera-sem-pergunta)), o `allow` do contexto, os servidores MCP que o `config/mcp.toml` marca com `allow`). Valem em **toda** sessão, com ou sem orquestrador |
| **Guard (hook)** | Um agente do AiDW não edita o working copy principal de um repositório com worktree de demanda ativo; a conversa principal fica livre. Comandos de shell não são verificados (as tarefas apontam só para o worktree), com uma exceção: `git commit` num worktree de demanda que ainda tem ajuste de teste (`AIDW-TEST`) é recusado, em qualquer sessão |
| **Guard só-leitura entre provedores** | `aidw.py guard snapshot\|check` tira o retrato do worktree antes de um agente só-leitura de outro provedor (`explorer`, `researcher`, `planner`, `reviewer`, `qa`, `documenter`) e confere depois; qualquer edição devolve `state: "agent_wrote"` → `HUMAN_APPROVAL`. Fora do T3, os adaptadores CLI também aplicam `--disallowedTools` (Claude), `-s read-only` (Codex), `--settings` negando `write_file(*)` e `command(*)` (Antigravity) e regras de permissão por execução (OpenCode) |
| **Worktree** | O código da demanda fica fora do seu working copy; o `worktree remove` recusa worktree com alteração local ou commit não publicado |
| **Escopo por agente** | Cada papel tem só as ferramentas e os MCPs que precisa (`tools`/`disallowedTools` do subagente). O contexto pode bloquear ferramentas por papel (ex.: só o orquestrador comenta no card, depois do seu OK); um bloqueio que só alguns contextos têm é cobrado pelo hook do guard, pelo contexto da sessão |
| **Validadores do contexto** | Operações de risco passam por scripts que recusam o que não é permitido (ex.: SQL só leitura, executado dentro de `ROLLBACK`) |
| **Ação travada → proposta** | O agente que precisa de uma ação travada devolve o comando ou texto exato com `policy_requires_approval`; o orquestrador junta as propostas e pede o seu OK uma vez. Uma recusa nunca é contornada com outra ferramenta, script ou comando |
| **Travas da delegação (mod)** | O `aidw-mods` confere chamadas `Agent` contra `<demanda>/routes.json` e os 7 agentes base, recusando `model` não pedido, falta da pasta da demanda ou insumo colado ([mods.md](mods.md#travas-da-delegação)) |
| **Filtro de segredos (mod)** | O resultado das ferramentas é mascarado antes de entrar na conversa: ficam só o nome e o tamanho do segredo ([mods.md](mods.md#filtro-de-segredos)) |
| **Contextos privados e trava de privacidade** | O repositório do contexto é próprio e ignorado pelo Git do AiDW; `doctor`, `context check` e `tests/run.py` falham se isso deixar de valer ou se algum termo de `[privacy] terms` vazar para arquivos versionados do AiDW |
| **Segredos** | Nunca em arquivo, log, plano, revisão ou comentário. O `doctor` só confere se as variáveis existem; o `context list` mostra o remoto só pelo host; as cotas dos provedores não trazem dados da conta |

### O que o `install` libera sem pergunta

O `allow` que o `install` grava no `~/.claude/settings.json` cobre, nas formas Bash e PowerShell (com aspas, barra normal
ou invertida e caminho do Git Bash):

- `record *`, `status`, `status *`, `doctor`, `project *`, `demand *`, `session *`, `worktree *`, `context *`, `kb *`,
  `route *`, `guard *`, `host`, `host *`, `models`, `models *`, `delegate *`, `providers`, `providers *`, `workers`,
  `workers *` e `opencode` (sem argumentos);
- o `allow` do contexto e os servidores MCP que o `config/mcp.toml` marca com `allow`.

`delegate *` inicia agentes que escrevem código sem pergunta; as outras camadas continuam valendo (guard do worktree,
políticas, `deny`). **Não** são liberados e continuam pedindo: `install`, `apply`, `setup`, `configure`, `uninstall`,
`migrate` e `opencode *` (atualiza o OpenCode e agenda a tarefa). O `ask` e o `deny` não mudam: commit e push continuam
pedindo quando o `git_ask` do contexto os lista (o habitual), como qualquer outra regra marcada como `ask`.

## Provedores de CLI no Claude Code

Os provedores ligados no Claude Code ([commands.md](commands.md#provedores-no-claude-code)) rodam cada um sob um
contrato restrito:

- **OpenCode** roda os papéis que escrevem. As ferramentas de edição dele são recusadas fora da pasta da demanda e,
  para o Dev, do diretório de trabalho; papéis de leitura editam só a pasta da demanda; commit, push e o que as
  políticas pedem ou negam ficam bloqueados pelas regras de permissão dele. Um comando de shell ainda pode gravar
  arquivos, por isso a trava de leitura continua conferindo o worktree.
- **Codex** roda a segunda opinião do revisor no sandbox só-leitura (`codex exec -s read-only`). O AiDW não lê
  nenhuma credencial do Codex; usa o login salvo pela própria CLI.
- **Antigravity** (`agy`) aceita só papéis de leitura. Roda com permissões que negam `write_file(*)` e `command(*)`:
  sem escrita e sem terminal. O AiDW não lê nenhuma credencial do Antigravity; usa o login salvo pela própria CLI.
- **Cotas** são consultadas nas próprias CLIs (`agy usage`, `codex app-server` → `account/rateLimits/read`, e o login
  salvo pelo OpenCode, mantido em memória e enviado só para `opencode.ai`). As respostas viram só janelas do plano e
  horários de renovação: nenhum id de conta, e-mail ou token entra na saída, no painel ou nos mods. O painel Provedores
  mostra as porcentagens e os horários de renovação.

## Políticas do núcleo

Em `orchestrator/policies/`, para o orquestrador e todos os agentes:

| Política | Resumo |
|---|---|
| `git.md` | Nunca force push; nunca apagar branch protegida; nunca merge sem revisão e aprovação humana; nunca reescrever histórico publicado; uma branch por spec |
| `database.md` | Produção só leitura; operações destrutivas com aprovação; migração validada fora de produção; SQL gerado passa pelo `database-safe` |
| `production.md` | Nada de deploy, restart, mudança de configuração ou de dado em produção sem aprovação; ambiente desconhecido é tratado como produção |
| `secrets.md` | Nunca imprimir segredo; nunca ler `.env`; referência só pelo nome da variável |
| `permissions.md` | O CLI aplica as regras geradas pelo `install`; o que precisa de aprovação volta como recusa e é proposto |

O contexto acrescenta as do time (aprovações, ambientes permitidos, escrita no board, escopo).

## Quando você aprova

O fluxo roda sozinho na rotina (ler código, planejar, delegar, build, testes, git local). Você aprova:

- as operações git que o contexto marca como `ask` (em geral `commit`, `push`, `pull`, `merge`, `rebase`, `reset`,
  `checkout`/`switch`, `cherry-pick`, `revert`, `tag`, apagar branch);
- SQL de escrita e o que mais o contexto marcar;
- chamadas de API que mudam estado;
- comentários em card ou PR (as pendências para a QA no OK da PR; na PR de outro dev, na revisão final);
- o que estiver na sua lista `ask` ou na do contexto.

O prompt de permissão do CLI é o ponto de aprovação.
