# Claude Code Projects

Num Project, o chat principal só distribui trabalho: as skills, o plugin e os mods do AiDW não chegam até ele. O trabalho
roda em **threads**, cada uma na própria máquina na nuvem. O AiDW se divide do mesmo jeito: o chat principal segue um
texto curto, e cada thread conduz uma demanda com o fluxo de verdade.

## Configurar uma vez

1. Adicione ao projeto: este repositório, o repositório **privado** do seu contexto e os repositórios de produto. Cada
   repositório de produto precisa ter o nome da pasta usada no `context.toml` (`C:/Repos/App` casa com o repositório `App`).
2. O ambiente do projeto precisa ter o que seu build e seus testes usam. Comandos só de Windows não funcionam lá.
3. Cole isto nas instruções do projeto:

```text
Este projeto usa o AiDW.

SE VOCÊ É O CHAT PRINCIPAL DO PROJETO: você distribui o trabalho, não o executa.
- Uma thread por demanda. Antes de abrir, veja se a demanda já tem thread e, se tiver, mande a mensagem para ela.
- Abra a thread com: "AiDW <go|ask|plan|review> <id da demanda>: <o pedido do usuário, com as palavras dele>".
  go = construir, corrigir ou retomar; ask = uma pergunta; plan = uma estimativa ou um card; review = a PR de outra pessoa.
- Nunca planeje, escreva código, aprove ou responda pelo usuário. Quando uma thread esperar uma aprovação, diga ao
  usuário qual thread é e o que ela pede; a resposta é dada dentro da thread.
- Se pedirem o status, responda com o que as threads informaram. Para a lista completa, abra uma thread com
  "AiDW status".

SE VOCÊ É UMA THREAD:
1. Ache a pasta AI-DEV entre os repositórios clonados e rode: python3 <AI-DEV>/aidw.py cloud start --language pt-BR
2. A resposta é um JSON. Com "ok": false, conte o erro ao usuário e pare. Senão, leia inteiro o arquivo de "read" e
   siga-o. Avise o usuário se houver algo em "missing_repos" ou "warnings".
3. Para "AiDW status": rode python3 <AI-DEV>/aidw.py demand list --active, mostre o resultado e pare.
Você pode dar push na branch da demanda, e na branch aidw-state do repositório do contexto, sem perguntar. Abrir PR
continua precisando do OK do usuário na thread.
```

Com mais de um contexto no projeto, acrescente `--context <nome>` ao `cloud start`.

## O que acontece numa thread

- O `cloud start` liga o contexto, traz as demandas salvas e escreve as instruções como arquivos em `.aidw/cloud`.
- Cada `demand set` também salva a pasta da demanda (plano, revisões, status) na branch **`aidw-state`** do repositório
  do contexto. Nenhuma outra branch muda. Um arquivo com algo que pareça segredo, ou maior que 10 MB, fica de fora e é citado.
- Quando o `verify` passa, o código vai para a branch da demanda, antes da sua aprovação, porque o disco da thread pode sumir.
- Uma thread nova continua da etapa salva e dessa branch. Mantenha uma thread por demanda: uma thread antiga é recusada
  ao tentar salvar por cima de um estado mais novo.
- O `/aidw:done` grava o conhecimento na branch atual do contexto. Se ela não for a principal, faça o merge.

## O que muda em relação à sua máquina

- **Sem travas:** a trava de commit, o guard e os painéis são hooks e mods, e os Projects não os carregam dos
  repositórios. Lá, as regras são só instruções. Proteja suas branches principais no GitHub.
- Sua máquina não lê a `aidw-state`; por isso, uma demanda começada num Project continua num Project.
