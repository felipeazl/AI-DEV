# Guia

[English](../guide.md)

## O fluxo

| Etapa | O que acontece | Quem |
|---|---|---|
| `UNDERSTAND` | Lê o card e a base de conhecimento; escreve o resumo | chat |
| `PLAN` | Confere o código e escreve o plano, em entregas pequenas | chat |
| `PLAN_APPROVAL` | Você aprova ou ajusta o plano | **você** |
| `IMPLEMENT` | Muda o código em um worktree e roda o `verify` | coder, ou o chat quando é pequeno |
| `REVIEW` | Procura critério não atendido, bug e falha de segurança; o que for real é corrigido | reviewer |
| `USER_REVIEW` | Você vê o resultado, os achados e o que conferir à mão | **você** |
| `PR` | Escreve o PR; com um OK, faz commit, push e abre | chat |
| `DONE` | O `/aidw:done` salva o que foi aprendido | **você** |

Depois do PR, `CODE_REVIEW` e `QA_TEST` dizem que a demanda está com outras pessoas. Um bug ou uma mudança pedida volta
para `IMPLEMENT`, sem plano novo. Perguntas têm uma etapa só, `ANSWER`.

## Agentes e modelos

| Agente | Modelo | Quando sobe |
|---|---|---|
| explorer | Haiku, `medium` | nunca: faça perguntas menores |
| coder | Sonnet, `medium` | uma falha → Sonnet `high`; duas → Opus `medium` |
| reviewer | Sonnet, `high`; da segunda rodada em diante, `medium` | entrega de risco → Opus `medium`, só na primeira rodada |

Uma entrega é de risco quando o plano cita `contract`, `migration`, `sql_write`, `concurrency` ou `auth`. Da segunda
rodada em diante, o reviewer roda no Sonnet `medium`, a não ser que as correções mexam em autenticação, gravação de dados,
migração, qualquer script de banco ou código muito complexo. Você sempre pode pedir outro modelo: "use o Opus
nesta". O chat usa o modelo que você escolheu no Claude Code.

O `aidw.py route` aplica essa tabela, que fica em `orchestrator/config/routing.toml`. Um contexto pode mudá-la.

## `verify`

`python aidw.py verify <demanda>` roda os comandos `build`, `test` e `verify` de cada sistema nos worktrees da demanda. O
resultado vai para `verification.json`, preso ao conteúdo exato dos arquivos: qualquer edição depois pede outra execução.

No worktree de uma demanda, o Claude Code recusa o `git commit` sem resultado aprovado. Um sistema sem comandos aparece
como não verificado e não bloqueia. Para desligar a trava: `[verify] commit_gate = false`.

A trava é um hook: um lembrete, não uma garantia. Se a própria checagem falhar, o commit passa. Mantenha os mesmos
comandos no seu CI.

## Onde ficam as coisas

- **Worktrees:** `<raiz dos worktrees>/<demanda>/<repo>` (`C:/wt` no Windows, `~/wt` nos outros). Sua cópia de trabalho
  nunca é tocada. O `/aidw diff` leva o painel de diff de um repositório para outro.
- **Pasta da demanda:** `<state dir>/<demanda>/`, com `demand.json` (status e etapa), resumo, plano, revisões,
  `verification.json` e `metrics.md`.
- **Base de conhecimento:** no repositório do seu contexto ([contextos](contexts.md#base-de-conhecimento)).

Para retomar, abra um chat no worktree e chame `/aidw go`, ou `/aidw go <demanda>` de qualquer lugar.

## No Claude Code

O plugin `aidw-mods` mostra a demanda em uma faixa acima do prompt, com botões para os painéis **Geral**, **Métricas** e
**Testes e Review**. Ele também registra o custo de cada agente, recusa delegação com o modelo errado e esconde segredos
nos resultados das ferramentas. `/strip` oculta a faixa; `[mods] panel = false` em um contexto desliga os painéis.

## No T3 Code

É no T3 que outros provedores trabalham. Cada função tem seu provedor e modelo:

```text
python aidw.py providers                          # o que está ligado e quem faz o quê
python aidw.py providers assign code codex        # explore | code | review
python aidw.py providers model code auto
```

Por padrão, o próprio chat do T3 faz a revisão. Uma demanda de código roda em uma thread só dela, porque o painel de diff
do T3 só mostra os worktrees que ele cria; o AiDW dá o link. Se um provedor ou modelo estiver indisponível, o AiDW para e
avisa, em vez de trocar.

## Vindo da v5

- **Demandas abertas continuam.** Uma etapa que não existe mais é lida como a equivalente da v6.
- **Os nomes antigos dos modos funcionam:** `fix` → `go`; `explain` e `investigate` → `ask`; `survey`, `refine` e `card` →
  `plan`; `pr-review` → `review`; `kb-review` → `knowledge review`.
- **Agentes removidos** (`planner`, `qa`, `documenter`, `researcher`): as regras deles em um contexto são ignoradas com um
  aviso. Leve o que ainda importa para `orchestrator.md`, `coder.md` ou `reviewer.md`.
- **Codex CLI e Antigravity** como host, e os provedores por CLI dentro do Claude Code, saíram da linha principal. Antes de
  atualizar, rode `python aidw.py uninstall` com a versão antiga para limpá-los.
