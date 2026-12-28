# Mods (só Claude Code)

Mods são plugins de *function hooks* do Claude Code: código que roda dentro da sessão, desenha na tela (faixa acima do
prompt, painéis, status) e reage a eventos (uma ferramenta chamada, uma mensagem enviada, um subagente que terminou). O
AiDW traz os dele no plugin **`aidw-mods`**, que o `install` instala junto com o plugin `aidw`.

**Só existem no Claude Code.** Codex e Gemini não têm mods ([claude-and-codex.md](claude-and-codex.md)).

Os mods falam o `[ui] language` do `aidw.config.toml` (uma tag `pt*` mostra em português, o resto em inglês;
[configuration.md](configuration.md#idioma)).

## Quando ficam ligados

Os mods do AiDW ficam ligados **só no modo orquestrador**:

- **Ligar:** quando o `/aidw` escolhe um modo do orquestrador (`go`, `fix`, `survey`, `ask`, `investigate`, `card`,
  `kb-review`, `refine`, `explain`), o roteador registra a sessão em `state/sessions.json` com
  `aidw.py session bind --mode <modo>` (lê `CLAUDE_CODE_SESSION_ID`), e o `aidw-mods` confere esse registro a cada
  mensagem. O `/aidw exit` e o `/aidw:done` tiram a sessão do modo (`session unbind`, e o hook do guard onde o cliente
  manda o comando de barra para ele).
- **Qual demanda:** o registro guarda o contexto, o id e a pasta da demanda (`session bind --demand <id>`, e todo
  `demand set` numa sessão registrada). O mod lê a pasta dali, sem deduzir a demanda do texto, então qualquer id
  funciona. Sem demanda no registro, vale a pasta do chat quando ele abriu na demanda ou num worktree dela.
- **Desligar:** `/aidw exit` ou `/aidw:done` tiram a sessão do registro, e os painéis fecham.

Fora do modo orquestrador eles não travam, não gravam, não filtram nem mostram nada, exceto o painel Provedores e o
`/providers`, que funcionam em qualquer sessão (não precisa de demanda).

**Os painéis ficam ligados em todo contexto.** Um contexto pode desligá-los no `context.toml`:

```toml
[mods]
panel = false
```

Aí os painéis não abrem, `/panel`, `/metrics` e `/review-tests` não são registrados e a faixa fica sem os botões. Todo o
resto (métricas, travas, filtro de segredos, notas no prompt, estado depois da compactação) vale em qualquer contexto.

## Visão geral

| Mod | Para quê | Onde |
|---|---|---|
| [Faixa da demanda](#faixa-da-demanda) | Demanda, etapa, barras de contexto e de uso do plano, agentes rodando, botões dos painéis | acima do prompt |
| [Painéis](#painéis) | Geral, Métricas e Testes e Review, só informativos ([panel.md](panel.md)) | ao lado do chat, pelo botão ou pelo comando |
| [Painel Provedores](#painel-provedores) | Os provedores de CLI da máquina: estado, botões de ligar/desligar e cotas dos planos | ao lado do chat, pelo botão ou por `/providers` |
| [Métricas sozinhas](#métricas-sozinhas) | Cada delegação vira linha do `metrics.md`; cada turno do orquestrador soma no `orchestrator-metrics.md` | resultado do agente, fim do turno |
| [Travas da delegação](#travas-da-delegação) | Regras do orquestrador que o modelo pode esquecer, conferidas antes de o agente rodar | a chamada é recusada |
| [Contexto enxuto](#contexto-enxuto) | Compacta a conversa parada antes de o cache expirar | fim do turno |
| [Economia do orquestrador](#economia-do-orquestrador) | Código lido no chat do orquestrador | aviso ao modelo |
| [Filtro de segredos](#filtro-de-segredos) | Nenhuma linha da conversa leva o valor de um segredo | status |
| [Notas no prompt](#notas-no-prompt) | `[[nota]]` numa mensagem leva a nota junto | contexto da mensagem |
| [Estado depois da compactação](#estado-depois-da-compactação) | O orquestrador não perde o fio | linha na conversa |

## Faixa da demanda

```text
US 1234  Revisão  Acme  Espera você              Contexto ▰▰▱▱▱ 41%, 82k   7d 58%   5h ▰▰▰▰▰ 91%, renova 16:40
──────────────────────────────────────────────────────────────────────────────────────────────────────────────
● Coder  Sonnet medium              fix r1                                                     184k, 2m10s
● Busca  DeepSeek v4.1 Flash high   E2   editou calc.py                                          42k, 1m12s
                                                              Diff  Geral  Métricas  Testes e Review 4
```

1. **A demanda e o consumo:** o id, a etapa, o contexto da demanda, **Espera você** quando a etapa é sua (aprovação, triagem, sua revisão de
   código, teste manual, PR, revisão final) e, do outro lado, o contexto deste chat em % da janela em que o Claude compacta a conversa e as
   janelas de uso do plano (7d e 5h). O contexto tem uma barra fina; a janela só ganha uma perto do limite.
2. **Os agentes rodando**, uma linha por agente: nome, modelo e effort, label, última ação (nas execuções do DeepSeek),
   tokens e tempo. Sem agente, nada aparece. Quando não cabem na altura, a última linha resume o resto.
3. **Os botões** **Diff** (roda `/aidw diff`, quando a demanda tem repositório), **Geral**, **Métricas** e **Testes e
   Review** (**Dúvidas** no levantamento), com o número do que espera decisão.

As barras ficam amarelas a partir de 75% e vermelhas a partir de 90%; a partir de 75%, o 7d e o 5h mostram a hora local
em que a janela renova. As janelas de uso só aparecem em conta de assinatura. A faixa some em `DONE`; **`/strip`** esconde
e mostra. Ela atualiza ao vivo: o contexto a cada resposta, a demanda quando um arquivo da pasta dela muda.

## Painéis

Quatro painéis, cada um ao lado do chat, abertos só quando você pede, pelo botão da faixa ou pelo comando:

| Painel | Comando | Desenvolvimento | Revisão de PR | Levantamento |
|---|---|---|---|---|
| Geral | `/panel [aba]` | mapa da demanda, critérios e regras | mapa | mapa, card × código, estimativa |
| Métricas | `/metrics` | consumo | consumo | consumo |
| Provedores | `/providers` | provedores de CLI da máquina e cotas | igual | igual |
| Testes e Review | `/review-tests` | Revisão · Testes | Comentários | Dúvidas |

`/panel <aba>` abre o painel que tem a aba (`/panel review`, `/panel tests`, `/panel comments`, `/panel questions` — ou
os nomes em português `revisao`, `testes`, `comentarios`, `duvidas` — abrem Testes e Review; `/panel metricas` abre
Métricas; `/panel provedores` abre Provedores). **Os painéis da demanda só informam:**
manter ou descartar um achado, o resultado de um passo manual, o que publicar, aprovar uma PR e responder uma dúvida são
decididos no chat. O que cada painel mostra e de onde vem cada dado: [panel.md](panel.md).

## Painel Provedores

O `/providers` (ou o botão **Provedores** da faixa) abre os provedores de CLI desta máquina; não precisa de demanda e
funciona fora do modo orquestrador. Detalhado em [panel.md](panel.md#provedores).

- **Cartões** de **Claude**, **OpenCode**, **Codex** e **Antigravity**: os ligados mostram as funções atuais, as cotas e o
  botão **Desligar**; os desligados ficam apagados com **Ligar** e continuam mostrando a versão; bloqueado ou não
  instalado mostra o motivo. Cada cartão mostra a versão instalada, o estado da atualização (com **Atualizar** quando
  há) e os modelos novos desde a última checagem (`novo: …`); o rodapé mostra a última checagem e **Checar agora**.
- **Quem faz o quê** atribui cada função a um provedor com `aidw.py providers assign <função> <provedor>` e escolhe a
  família de modelo com `aidw.py providers model <função> <família|auto> --provider <efetivo>` (ou `Automático`); a
  família escolhida mostra o `model_id` embaixo da linha. Provedor desligado é ligado junto, e uma ação de provedores
  roda por vez.
- **Atualizar** roda `aidw.py updates run --provider <nome> --json` (limite de 10 minutos, o máximo do host) sem bloquear o resto do
  painel, um por provedor, e **Checar agora** roda `aidw.py updates check --json`.
- O botão de ligar/desligar roda `aidw.py providers on|off <nome>`. A mudança vale para todos os chats do Claude Code da
  máquina já na próxima delegação, e o que está rodando termina normalmente; não gasta tokens.
- Cada provedor ligado mostra as cotas do plano (`5h`, `7d`, `30d`), consultadas na CLI do provedor; um erro aparece
  embaixo do provedor e não esconde os outros. Na faixa, um provedor ligado só aparece quando uma janela chega a 75%, e
  o hover sobre o consumo lista todos os provedores ligados com as cotas (ou o motivo curto de não haver).

## Métricas sozinhas

Toda delegação do AiDW (um `Agent` cujo prompt traz `Demand folder:`) vira uma linha no `metrics.md` quando o agente
termina. O mod roda o `aidw.py record` com os números medidos pelo Claude Code: tokens, chamadas de ferramenta, duração e
o `state` lido do JSON final do agente.

- **Label:** vem do nome do arquivo da tarefa (`task-coder-taxa.md` → `taxa`); sem tarefa, da descrição da chamada.
- **O que o orquestrador recebe:** o resultado volta com `AiDW: delegation recorded…` e o cabeçalho e o resumo para
  mostrar. Com ela, o orquestrador **não** roda o `record`; sem ela, ou se o mod disser que não conseguiu, ele roda.
- **Agente em segundo plano:** a linha é gravada quando ele termina, e o aviso chega como nota na conversa. O agente
  pendente fica no estado da sessão, então um `/reload-plugins` ou um `install` no meio do caminho não o perde.
- **Custo:** o mod soma o uso de todas as respostas do subagente (entrada, cache escrito, cache lido, saída) e o `record`
  grava o equivalente em preço de API na coluna *Cost (USD)* (preços conferidos em 26/12/2026).
- **O orquestrador:** no fim de cada turno do chat principal, o mod soma o uso do turno no `orchestrator-metrics.md` da
  demanda pelo `aidw.py record --orchestrator`: uma linha por sessão e modelo, com o custo equivalente, e uma seção por
  etapa. É o que o `metrics.md` não mostra e costuma ser a maior parte do gasto.

## Travas da delegação

Antes de um `Agent` do AiDW rodar, o mod confere a chamada pelo `<demanda>/routes.json` (gravado por `aidw.py route`) e
pelos 7 agentes base que o `install` grava em `.aidw/runtime.json`, repassando `model` e `effort` ao `aidw.py record`.
Ele recusa, com o motivo (`AiDW (trava da delegação): …` em português, `AiDW (delegation lock): …` em inglês), quando:

| Regra | Recusa quando |
|---|---|
| Modelo | a chamada passa `model` sem rota ativa em `routes.json` e você não falou de modelo nas mensagens recentes |
| Formato | falta `Demand folder:` no prompt |
| Agente | o `subagent_type` não é um dos 7 agentes base cadastrados ou o agente está desligado |
| Rota de provedor | o `route` deixa o papel no chat ou manda para um provedor de CLI ([commands.md](commands.md#provedores-no-claude-code)) |
| Insumo colado | o prompt passa de 6.000 caracteres (diff, plano e revisão vão por caminho) |

Não há trava de rodadas: a demanda itera até terminar.

## Contexto enxuto

Voltar depois de uma hora parado regrava a conversa inteira no cache, a preço cheio. Por isso, no fim de cada turno do
orquestrador, o mod agenda uma compactação para **50 minutos** depois (antes de o cache expirar):

- Qualquer mensagem antes disso cancela o agendamento; um novo começa no fim do próximo turno.
- Quando o tempo passa, ele mede o contexto de novo e só compacta com **100k tokens ou mais**; o resumo guarda o que está
  com você (a pergunta, a aprovação), a próxima ação, os agentes em andamento e as decisões não gravadas, e o estado da
  demanda volta logo em seguida.
- Os limites são `IDLE_MS` e `IDLE_MIN` em `hooks/aidw.ts`.

## Economia do orquestrador

A regra mais cara de quebrar é o orquestrador ler código no próprio chat, porque esse texto fica no contexto até o fim da
demanda. Quando o orquestrador lê um arquivo de código fora da pasta do AiDW, o mod conta a leitura e acrescenta ao
resultado um aviso para delegar ao explorer. Uma verificação pontual de premissa (skill `verify-premise`) continua
valendo.

## Filtro de segredos

O resultado de cada ferramenta do orquestrador e dos agentes passa pelo filtro antes de virar linha da conversa,
inclusive o que volta com erro (uma connection string numa exceção). Ele mascara o valor e deixa só o nome e o tamanho,
como pede a política de segredos: `Password=«segredo ocultado: Password, 5 caracteres»`.

- **Pega:** senha de connection string (`Password`, `Pwd`, `AccountKey`, `SharedAccessKey`, `Client Secret`); campos
  JSON de senha, segredo, token, `apiKey`, `connectionString`; variáveis de ambiente `*_TOKEN`, `*_SECRET`,
  `*_PASSWORD`, `*_API_KEY`, `*_PAT`; tokens `Bearer`, JWT, chave privada PEM e formatos conhecidos de chave de API.
- **Não pega:** placeholders (`${VAR}`, `%VAR%`, `<senha>`) e código.
- **Status:** quantos segredos foram ocultados. O filtro é idempotente.

## Notas no prompt

Numa mensagem sua, `[[nome-da-nota]]` leva o texto daquela nota da base de conhecimento junto da mensagem (até três notas
por mensagem).

## Estado depois da compactação

Quando a conversa do orquestrador é compactada, o mod relê a demanda do disco e acrescenta um resumo do estado à **sua
primeira mensagem depois da compactação**, uma vez só: a etapa, a pasta e os worktrees, a rodada do laço e os achados
abertos, e o lembrete de reler a skill e os artefatos.

## Configuração

O `install` grava a raiz do AiDW desta máquina no plugin. Dois campos podem ser trocados nas configurações de plugin do
Claude Code: `aidwRoot` (a pasta do `aidw.py`) e `python` (o comando do Python, padrão `python`).

## Desenvolver um mod

- **Fonte:** `mods/aidw-mods/` é o plugin e a fonte da verdade. O `install` copia tudo, menos `tests/`, para
  `.aidw/marketplace/plugins/aidw-mods/`, onde o Claude Code o lê. Depois de mudar a fonte: `python aidw.py install` e
  `/reload-plugins` (ou um chat novo).

| Arquivo | O que tem |
|---|---|
| `hooks/register.tsx` | **o único arquivo que toca o engine (`$`)**: hooks, leitura do disco, `git`, `aidw.py record`. O `$` não atravessa `import` |
| `hooks/views.tsx` | as telas da faixa e dos painéis; recebem a tabela de elementos e as ações de navegação, nunca o `$` |
| `hooks/snapshot.ts` | o retrato da demanda (`wanted` diz o que ler, `buildSnapshot` monta) |
| `hooks/artifacts.ts` | os parsers dos artefatos (achados, triagem, critérios, roteiro, levantamento…) |
| `hooks/guards.ts` | as travas da delegação |
| `hooks/secrets.ts` | o filtro de segredos |
| `hooks/i18n.ts` | todo texto visível ao usuário, em inglês e português |
| `hooks/names.ts` | os nomes de arquivo de artefato que o mod lê (só os atuais: o `aidw.py migrate` renomeia os antigos) e as palavras em inglês e português que ele lê no texto dos artefatos |
| `hooks/aidw.ts` | prompt da delegação, `metrics.md`, `orchestrator-metrics.md`, `routing.toml`, limites do contexto |
| `types/index.d.ts` | o contrato do estado (`PluginState['aidw-mods']`) e os tipos do retrato |

- **Um mod novo** entra como mais hooks no `register.tsx`; a lógica pura vai num arquivo próprio, com teste. Os mods
  ligam só no modo orquestrador (o atom `active`).
- **Conferir:**

```powershell
claude plugin validate mods/aidw-mods
claude plugin test mods/aidw-mods
```

O primeiro lê o manifesto e o módulo como o engine vai ler. O segundo roda `tests/*.test.ts` contra o engine, com
demandas de exemplo para cada uso.
