# AiDW

[English](README.md)

**AI Development Workflow** para **Claude Code** e **T3 Code**. Uma ideia: **o chat pensa, três agentes trabalham e um
script prova.**

```text
/aidw go 1234

 entender ─► planejar ─► VOCÊ APROVA ─► implementar ─► verificar ─► revisar ─► VOCÊ APROVA ─► PR
             chat                       coder          script       reviewer                 chat
```

- **Você decide duas vezes:** o plano e a entrega. Ações de risco, como commit e push, também perguntam.
- **Barato por padrão:** o Haiku explora, o Sonnet codifica e revisa, e um modelo mais forte só entra depois de uma falha
  ou em mudança de risco.
- **Provado, não prometido:** em um worktree do AiDW, o commit exige build e testes passando naquele código exato.
- **Ele lembra:** cada demanda continua de onde parou, e o que foi aprendido vai para uma base de conhecimento do seu time.

## Instalar

Você precisa de Python 3.11+, Git e Claude Code (com login feito). O Node.js só é necessário para MCPs locais.

```powershell
git clone https://github.com/felipeazl/AI-DEV.git C:\AiDW
cd C:\AiDW
git clone <url do seu contexto> contexts\<nome>   # opcional: as regras do seu time
.\setup.ps1                                       # Linux/macOS: ./setup.sh
python aidw.py install
.\doctor.ps1                                      # termina com READY ou NOT READY
```

Abra um **chat novo** e teste algo que não muda nada: `/aidw ask como X está implementado?`

- **Atualizar:** `git pull`, `python aidw.py install`, chat novo.
- **Desinstalar:** `python aidw.py uninstall` remove só o que o `install` adicionou.

## Usar

| Comando | O que faz |
|---|---|
| `/aidw go 1234` | Leva um card ou uma tarefa até o PR. Sem argumento, retoma a demanda da pasta. Também serve para correções |
| `/aidw ask <pergunta ou erro>` | Responde com evidência, explica um fluxo ou acha a causa raiz. Só leitura |
| `/aidw plan 1234` | Confere um card no código, levanta as dúvidas, estima ou redige um card novo. Sem código |
| `/aidw review 5678` | Revisa o PR de outra pessoa; você escolhe o que é publicado |
| `/aidw:list` | Demandas abertas, por quem está com a vez |
| `/aidw:done` | Fecha a demanda e salva o que foi aprendido |

Com texto livre, `/aidw <o que você quer>` sugere o modo.

## Documentação

| Documento | Conteúdo |
|---|---|
| [Guia](docs/pt-BR/guide.md) | O fluxo, os agentes e modelos, o `verify`, worktrees, T3 Code e a vinda da v5 |
| [Contextos](docs/pt-BR/contexts.md) | Regras, sistemas, permissões e base de conhecimento do seu time |
| [Projects](docs/pt-BR/projects.md) | O AiDW nas threads dos Claude Code Projects |
| [Referência](docs/pt-BR/reference.md) | Comandos, configuração, segurança e problemas comuns |

## Desenvolvimento

O `aidw.py` é a entrada, `aidw_core/` a implementação e `aidw_guard.py` o hook independente; só a biblioteca padrão.
Rode `python -m unittest discover -s tests` e `claude plugin test mods/aidw-mods` antes de um PR.
