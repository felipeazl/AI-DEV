import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { C } from '../hooks/views'

const STATE = 'C:/AiDW/contexts/x/demandas'
const SESSION = 's-orquestrador'
const METRICAS =
  '| Data | Agente | Modelo | Effort | Label | State | Turnos | Duração | Tokens entrada | Tokens saída | Custo | Limites |\n' +
  '|---|---|---|---|---|---|---|---|---|---|---|---|\n' +
  '| 2026-10-08 | codificador | opus | medium | rota | ok | 5 | 9s | 117,050 | — | — | — |\n'
const RUNTIME = {
  state_dir: STATE,
  context: 'x',
  variants: {
    planejador: ['planejador', 'planejador-medium'],
    codificador: ['codificador', 'codificador-medium'],
    revisor: ['revisor', 'revisor-medium', 'revisor-low'],
  },
  agents: {
    orchestrator: { name: 'orchestrator', enabled: true },
    planner: { name: 'planejador', enabled: true },
    coder: { name: 'codificador', display: 'Codificador', enabled: true, model: 'opus', effort: 'medium' },
    reviewer: { name: 'revisor', enabled: true },
  },
}

/** The three sample demands, one per kind. */
const DEMANDS: Record<string, Record<string, string>> = {
  'us-1': {
    'demand.json': JSON.stringify({
      id: 'us-1', title: 'Rota fast', step: 'CODER_FIX',
      history: [{ step: 'UNDERSTAND', at: '' }, { step: 'IMPLEMENT', at: '' }, { step: 'REVIEW', at: '' }, { step: 'CODER_FIX', at: '' }],
      repos: [{ repo: 'C:/p/Front', path: 'C:/wt/us-1/Front', branch: 'feature/1-rota', base: 'origin/dev' }],
    }),
    'metrics.md': METRICAS,
    'plan-us-1.md': '# Plano de Execução v2\nNível: padrao — um sistema\n\n## Critérios de aceite\n- [ ] CA1: abre a rota\n- [ ] CA2: mostra o erro\n',
    'test-plan-us-1.md': '## Matriz de cobertura\n| CA | Cenário | Passos | Esperado | Evidência | Tipo |\n|---|---|---|---|---|---|\n| CA1 | T1 | a | b | c | auto-browser |\n| CA2 | T2 | a | b | c | manual |\n',
    'qa-us-1-r1.md': '| CA1 | ✅ atendido | print |\n',
    'test-script-us-1.md': '| # | Passo | Esperado | Resultado |\n|---|---|---|---|\n| T1 | abrir a rota | tela abre | ✅ ok |\n| T2 | forçar erro | mensagem | |\n',
    'review-us-1-r1.md': '### R1-01 — IMPORTANTE — `src/a.ts:10`\n**O quê:** nome ruim\n',
    'review-us-1-r4.md': '### R4-01 — CRITICO — `src/b.ts:3`\n**O quê:** quebra o login\n',
    'triage-us-1-r4.md': '| ID | Sev. | Decisão |\n|---|---|---|\n| R4-01 | CRITICO | Corrigir |\n',
  },
  'pr-7': {
    'demand.json': JSON.stringify({
      id: 'pr-7', step: 'FINAL_REVIEW',
      repos: [{ repo: 'C:/p/App', path: 'C:/wt/pr-7/App', branch: 'pr/7', base: 'abc', pr: '7', source: 'def' }],
    }),
    'diff-pr7-App-r2.patch': 'diff --git a/x.cs b/x.cs\n--- a/x.cs\n+++ b/x.cs\n@@ -1 +1 @@\n-a\n+b\n',
    'review-pr-7-r1.md': [
      '### R1-01 — IMPORTANTE — `x.cs:1`', '**O quê:** troca o contrato', '**Rascunho do comentário de PR (7):**', '> Isto quebra o contrato.', '',
      '### R1-02 — SUGESTAO — `x.cs:2`', '**O quê:** nome', '', 'Voto sugerido: aguardar autor (`-5`).',
    ].join('\n'),
  },
  'pr-8': {
    'demand.json': JSON.stringify({
      id: 'pr-8', step: 'FINAL_REVIEW',
      repos: [
        { repo: 'C:/p/Portal', path: 'C:/wt/pr-8/Portal', branch: 'pr/8', base: 'a', pr: '8', source: 'b' },
        { repo: 'C:/p/Api', path: 'C:/wt/pr-8/Api', branch: 'pr/9', base: 'a', pr: '9', source: 'b' },
      ],
    }),
    'review-pr-8-r1.md': '### R1-01 — IMPORTANTE — `a.cs:1`\n**O quê:** trava a tela\n',
    'triage-pr-8-r2.md': [
      '# Triagem — pr-8, rodada 2', '', '## Comentários', '',
      '| C | PR | Sev. | Arquivo:linha | Origem | Recomendação | Situação |', '|---|---|---|---|---|---|---|',
      '| C1 | 8 | IMPORTANTE | `a.cs:1` | R1-01, B1-01 | publicar | publicado (thread 1), resolvido na r2 |',
      '| C2 | 8 | DUVIDA | geral | R1-D1 | publicar como pergunta | a decidir |',
      '| C3 | 9 | SUGESTAO | `b.cs:2` | R1-04 | não publicar | não publicado (r1) |', '',
      '### C1 — chamada síncrona na thread de UI', '> Tire o `Get` da thread de UI.', '',
      '### C2 — a modal reaparece a cada recarga', '> A modal deve reaparecer a cada recarga?', '',
      '### C3 — log duplicado', '> Um log só basta.', '',
      '## Votos', '', '| PR | Revisor | AiDW | Por quê |', '|---|---|---|---|', '| 8 | 5 | 10 | C1 resolvido |', '| 9 | 5 | sem voto | só o C3 |', '',
      '## Fora das PRs', '', '- **S1-01 (Tech Lead):** filtro por solicitação.', '',
      '## Publicado', '', '- C1: PR 8, thread 1.',
    ].join('\n'),
  },
  'lv-9': {
    'demand.json': JSON.stringify({ id: 'lv-9', title: 'Algo (levantamento)', step: 'ESTIMATE', repos: [] }),
    'survey-lv-9.md': [
      '# Levantamento', '**Estimativa:** 5 SP · 9–14 h · complexidade Média · confiança média', '',
      '## Pontos do card', '| # | Ponto | No código | Evidência |', '|---|---|---|---|',
      '| P01 | aceitar CPF | ✅ confirmado | `a.cs:1` |', '| P02 | e-mail | ⚠️ diverge | `b.cs:2` |', '',
      '## Dúvidas', '1. **Vale para PJ?** *Por que importa:* muda a regra. *Para:* PO.',
    ].join('\n'),
  },
  // the same development demand written with the new English file names and headings
  'us-2': {
    'demand.json': JSON.stringify({
      id: 'us-2', title: 'Fast route', step: 'CODER_FIX',
      history: [{ step: 'UNDERSTAND', at: '' }, { step: 'IMPLEMENT', at: '' }, { step: 'REVIEW', at: '' }, { step: 'CODER_FIX', at: '' }],
      repos: [{ repo: 'C:/p/Front', path: 'C:/wt/us-2/Front', branch: 'feature/2-route', base: 'origin/dev' }],
    }),
    'metrics.md': METRICAS,
    'plan-us-2.md': '# Execution plan v2\nLevel: padrao — one system\n\n## Acceptance criteria\n- [ ] CA1: opens the route\n- [ ] CA2: shows the error\n',
    'test-plan-us-2.md': '## Coverage matrix\n| CA | Scenario | Steps | Expected | Evidence | Type |\n|---|---|---|---|---|---|\n| CA1 | T1 | a | b | c | auto-browser |\n| CA2 | T2 | a | b | c | manual |\n',
    'test-script-us-2.md': '| # | Step | Expected | Result |\n|---|---|---|---|\n| T1 | open the route | screen opens | ✅ ok |\n| T2 | force an error | message | |\n',
    'review-us-2-r1.md': '### R1-01 — IMPORTANT — `src/a.ts:10`\n**What:** bad name\n**Recommendation:** rename it\n',
    'triage-us-2-r1.md': '| ID | Decision | Reason |\n|---|---|---|\n| R1-01 | keep | clearer |\n',
  },
}

/** Outside Windows the engine takes `C:/…` as relative and puts the current folder in front: drop it. */
const norm = (path: string) => path.replace(/\\/g, '/').replace(/^.*\/(?=C:\/)/, '')
const PROPS_BAND = { hasSurvey: false, isWorking: false, maxRows: 4, bodyColumns: 160, scroll: { offset: 0, bodyRows: 4 }, view: {} }
const PROPS_PANE = { title: 'AiDW', isFocused: true, bodyColumns: 160, placement: 'dock' as const, scroll: { offset: 0, bodyRows: 40 }, view: {} }

type Fake = {
  runs: (readonly string[])[]; fills: string[]; submits: string[]; contexts: string[]; toasts: string[]; opens: number; clock: ReturnType<typeof mock.clock>
  files: Record<string, string>
}

/** The result of a fake `$.process.run`. */
const proc = (stdout: string, exitCode = 0) => ({
  value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false },
})

/** A provider list row for the fake `aidw.py providers`. */
const providerRow = (name: string, label: string, over: Record<string, unknown> = {}) =>
  ({ name, label, active: false, state: 'off', reason: '', ...over })
const providersJson = (providers: unknown[], error = '', functions?: unknown[]) =>
  JSON.stringify({ providers, ...(functions ? { functions } : {}), error })

/** `fake` is the folder where the session opens. `panel: false` is a context without the panel. */
function fake(
  on: On,
  opts: { orchestrating: boolean; demand: string; folder?: string; cwd?: string; contextTokens?: number; compactAt?: number; panel?: boolean; background?: boolean; toolText?: string; toolError?: string; stdoutPrefix?: string; language?: string | null; providers?: string; providersUsage?: string; onProcess?: (argv: readonly string[]) => unknown },
): Fake {
  const files: Record<string, string> = {
    'C:/AiDW/.aidw/runtime.json': JSON.stringify({ ...RUNTIME, panel: opts.panel ?? true }),
    // the UI language of aidw.config.toml: these tests keep the old Portuguese strings; `language: null` = no config (English)
    ...(opts.language === null ? {} : { 'C:/AiDW/aidw.config.toml': `[ui]\nlanguage = "${opts.language ?? 'pt-BR'}"\n` }),
    'C:/AiDW/state/sessions.json': JSON.stringify(
      opts.orchestrating ? { [SESSION]: { plugin: 'aidw', argument: '', ...(opts.folder ? { folder: opts.folder } : {}) } } : {},
    ),
  }
  for (const [id, entries] of Object.entries(DEMANDS)) {
    for (const [name, text] of Object.entries(entries)) files[`${STATE}/${id}/${name}`] = text
  }
  const out: Fake = { runs: [], fills: [], submits: [], contexts: [], toasts: [], opens: 0, clock: mock.clock(on), files }
  on('ui.toast', ($, e) => {
    out.toasts.push(e.text)
    return { value: undefined }
  })
  on('turn.complete', ($, e) => ({ text: e.answer }))
  on('session.measure', ($, e) => ({ changed: [...e.changed] }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('command.register', ($, e) => ({ value: { command: e.name } }))
  on('session.id', () => ({ value: SESSION }))
  on('session.cwd', () => ({ value: opts.cwd ?? `C:/wt/${opts.demand}/repo` }))
  on('session.usage', () => ({
    value: {
      startedAt: 0,
      context: {
        percent: 41, tokens: opts.contextTokens ?? 82_000, window: 200_000,
        ...(opts.compactAt ? { breakdown: { rawMaxTokens: opts.compactAt } } : {}),
      },
      rateLimits: [
        { kind: 'seven_day', percentUsed: 58 },
        { kind: 'five_hour', percentUsed: 91, resetsAt: '2026-10-14T16:40:00Z' },
      ],
    } as never,
  }))
  on('ui.open', () => {
    out.opens += 1
    return { value: { isPlaced: true } }
  })
  on('ui.close', () => ({ value: undefined }))
  on('fs.read', ($, e) => {
    const text = files[norm(e.path)]
    return text === undefined ? { deny: `não existe: ${e.path}` } : { value: text }
  })
  on('fs.list', ($, e) => {
    const dir = `${norm(e.path)}/`
    const rest = Object.keys(files).filter(f => f.startsWith(dir)).map(f => f.slice(dir.length))
    const names = [...new Set(rest.map(r => r.split('/')[0] ?? ''))]
    return {
      value: names.map(name => ({
        name, kind: rest.includes(name) ? ('file' as const) : ('dir' as const), size: files[`${dir}${name}`]?.length ?? 1, mtimeMs: 0, isLink: false,
      })),
    }
  })
  on('fs.exists', ($, e) => ({ value: norm(e.path) in files }))
  on('prompt.fill', ($, e) => {
    out.fills.push(e.text)
    return { isFilled: true }
  })
  on('prompt.submit', ($, e) => {
    out.submits.push(e.text)
    out.contexts.push((e.context ?? []).join('\n'))
    return { text: e.text }
  })
  on('process.run', async ($, e) => {
    const custom = opts.onProcess?.(e.argv)
    if (custom !== undefined) return (await custom) as never
    if (e.argv.includes('providers') && e.argv.includes('--usage')) return proc(opts.providersUsage ?? '{}') as never
    if (e.argv.includes('providers')) return proc(opts.providers ?? '{}') as never
    if (e.argv.includes('--usage')) return proc('{}') as never
    out.runs.push(e.argv)
    const header = { header: '## Codificador - claude-opus Medium', resumo: 'Codificador (padrao) | 1.000 tokens' }
    return proc((opts.stdoutPrefix ?? '') + JSON.stringify(header)) as never
  })
  on('tool.call', ($, e) => opts.toolError !== undefined && e.tool !== 'Agent' ? { isError: true as const, result: opts.toolError, text: opts.toolError } : ({
    result: opts.background ? {
      status: 'async_launched', agentId: 'bg1', description: 'Revisar plano', prompt: e.tool === 'Agent' ? e.prompt : '', outputFile: 'C:/tmp/bg1.output',
    } : {
      status: 'completed', agentId: 'a1', prompt: 'p',
      content: [{ type: 'text', text: opts.toolText ?? 'feito\n{"state": "implementation_complete"}' }],
      totalTokens: 1000, totalToolUseCount: 5, totalDurationMs: 9000,
      usage: { input_tokens: 1, output_tokens: 1, cache_creation_input_tokens: 0, cache_read_input_tokens: 0, server_tool_use: null, service_tier: null, cache_creation: null },
    },
  }))
  return out
}

/** Finds a Text by the pattern or fails saying which (find returns undefined without saying what). */
async function has(view: { find: (q: { type: 'Text'; text: RegExp }) => Promise<unknown> }, text: RegExp): Promise<void> {
  if ((await view.find({ type: 'Text', text })) === undefined) throw new Error(`não desenhou ${text}`)
}

/** Lets the fire-and-forget updates settle. */
const flush = async () => {
  for (let i = 0; i < 40; i++) await Promise.resolve()
}

/** The reason of a refusal: `deny` for the test's own `$.tool.call`, or the error text. */
const why = (r: { deny?: string; text?: string; isError?: boolean }) => r.deny ?? (r.isError ? (r.text ?? '') : '')

const START = (id: string) => ({ cwd: `C:/wt/${id}/repo`, surface: 'terminal' as const, isInteractive: true })
const delegation = (over: { subagent_type?: string } = {}) => ({
  tool: 'Agent' as const,
  description: 'Codificar rota',
  subagent_type: over.subagent_type ?? 'aidw:codificador',
  prompt: `Tarefa: ${STATE}/us-1/task-codificador-rota.md. Pasta da demanda: ${STATE}/us-1.`,
})

test('desenvolvimento: a delegação vira métrica, a faixa e o painel mostram a demanda', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' })
  await $.session.start(START('us-1'))
  expect(f.opens).toBe(0) // panel v4: nothing opens by itself

  // the demand is at round 4: no round limit, the coder runs (panel v4)
  const ran = await $.tool.call(delegation())
  expect(f.runs.length).toBe(1)
  const argv = f.runs[0] ?? []
  expect(argv.slice(1, 3)).toEqual(['C:/AiDW/aidw.py', 'record'])
  for (const [flag, value] of [['--agent', 'aidw:codificador'], ['--label', 'rota'], ['--tokens', '1000'], ['--state', 'implementation_complete']] as const) {
    expect(argv[argv.indexOf(flag) + 1]).toBe(value)
  }
  expect((ran.context ?? []).join('\n')).toContain('## Codificador - claude-opus Medium')

  for (const surface of ['terminal', 'desktop'] as const) {
    // strip V2: demand, context, 7d and 5h (yellow from 75%, red from 90%, with the reset time)
    const band = await $.ui.mount({ plugin: 'aidw-mods', surface, component: 'AbovePrompt', props: PROPS_BAND })
    await has(band, /^US 1$/)
    await has(band, /^Contexto$/)
    await has(band, /^41%, 82k$/) // the context in % of the real window, with the tokens
    await has(band, /^58%$/)
    // the time is local (resetsAt comes in UTC), with the day in front when it is not today
    const reset = new Date('2026-10-14T16:40:00Z')
    const hm = `${String(reset.getHours()).padStart(2, '0')}:${String(reset.getMinutes()).padStart(2, '0')}`
    await has(band, new RegExp(`91%, renova (\\d\\d/\\d\\d )?${hm}`))
    expect(await band.find({ type: 'Text', text: /orçamento/ })).toBeUndefined()
    expect(await band.find({ type: 'Text', text: /espera você/i })).toBeUndefined() // CODER_FIX: it is the agent's turn
    // the panel buttons: a click opens the panel
    expect(await band.find({ key: 'open-general' })).toBeDefined()
    expect(await band.find({ key: 'open-metrics' })).toBeDefined()
    expect(await band.find({ key: 'open-providers' })).toBeDefined()
    // the demand has a worktree: Diff runs /aidw diff (a failed run does not break the strip)
    expect(await band.find({ key: 'run-diff' })).toBeDefined()
    await band.press({ key: 'run-diff' })
    const opened = f.opens
    await band.press({ key: 'open-decide' })
    expect(f.opens).toBe(opened + 1)
    await band.unmount()

    // General: a single page, no tabs — title, map (step) and the criteria block; no agents or links; the main numbers
    const general = await $.ui.mount({ plugin: 'aidw-mods', surface, component: 'Pane', requestId: 'aidw-general', props: PROPS_PANE })
    expect(await general.find({ key: 'tab-criteria' })).toBeUndefined()
    expect(await general.find({ key: 'tab-diffs' })).toBeUndefined()
    await has(general, /^Rota fast$/)
    await has(general, /etapa 5 de 11/)
    await has(general, /^abre a rota$/)
    expect(await general.find({ type: 'Text', text: /Ainda não há plano/ })).toBeUndefined()
    expect(await general.find({ type: 'Text', text: /último: codificador/ })).toBeUndefined()
    await has(general, /^117k$/)
    await general.unmount()

    // Metrics: the usage, without the delegation list or the artifact list
    const metrics = await $.ui.mount({ plugin: 'aidw-mods', surface, component: 'Pane', requestId: 'aidw-metrics', props: PROPS_PANE })
    await has(metrics, /^opus · medium$/)
    await has(metrics, /^117k$/)
    expect(await metrics.find({ type: 'Text', text: /arquivos na pasta da demanda/ })).toBeUndefined()
    await metrics.unmount()

    // Decisions: round as a selector, decision tabs
    const decide = await $.ui.mount({ plugin: 'aidw-mods', surface, component: 'Pane', requestId: 'aidw-decide', props: PROPS_PANE })
    await decide.press({ key: 'tab-review' })
    await decide.press({ key: 'review-round-review-us-1-r4.md' })
    await decide.press({ key: 'dt-kept' })
    await has(decide, /quebra o login/)
    await decide.press({ key: 'review-round-review-us-1-r1.md' })
    await decide.press({ key: 'dt-with-you' })
    await has(decide, /nome ruim/)
    // only informs: no deciding and nothing sent to the prompt; the decision is in the chat
    expect(await decide.find({ key: 'dec-R1-01-0' })).toBeUndefined()
    expect(await decide.find({ key: 'review-send' })).toBeUndefined()
    await has(decide, /^a decidir$/)
    await decide.press({ key: 'tab-manual' })
    await has(decide, /^Próximo · T2$/)
    expect(await decide.find({ key: 'manual-ok' })).toBeUndefined()
    expect(await decide.find({ key: 'evidencia-T2' })).toBeUndefined()
    await decide.unmount()
  }

  // /panel with a tab opens its panel
  const before = f.opens
  expect(JSON.stringify(await $.command.run({ command: 'panel', args: 'revisao' } as never))).toContain('painel Testes e Review aberto')
  expect(JSON.stringify(await $.command.run({ command: 'metrics', args: '' } as never))).toContain('Métricas aberto')
  expect(f.opens).toBe(before + 2)
})

test('sessão fora da pasta da demanda: acha a demanda pela pasta do registro da sessão', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'us-1', folder: `${STATE}/us-1`, cwd: 'C:/AiDW/contexts/x' })
  await $.session.start({ ...START('us-1'), cwd: 'C:/AiDW/contexts/x' })
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-general', props: PROPS_PANE })
  await has(pane, /^Rota fast$/)
  await pane.unmount()
})

test('o registro da sessão muda de demanda: o mod segue a pasta nova', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1', folder: `${STATE}/us-1`, cwd: 'C:/AiDW/contexts/x' })
  await $.session.start({ ...START('us-1'), cwd: 'C:/AiDW/contexts/x' })
  f.files['C:/AiDW/state/sessions.json'] = JSON.stringify({ [SESSION]: { plugin: 'aidw', folder: `${STATE}/pr-7` } })
  await $.prompt.submit({ text: 'segue', origin: { kind: 'composer' } } as never)
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^PR 7$/)
  await band.unmount()
})

test('session bind no meio do turno (sessão filha): o relógio liga a faixa sem esperar mensagem', async ($, on) => {
  const f = fake(on, { orchestrating: false, demand: 'us-1', cwd: 'C:/AiDW' })
  await $.session.start({ ...START('us-1'), cwd: 'C:/AiDW' })
  // the skill runs `aidw.py session bind --demand us-1` during the turn; no new message arrives
  f.files['C:/AiDW/state/sessions.json'] = JSON.stringify({ [SESSION]: { plugin: 'aidw', folder: `${STATE}/us-1` } })
  await f.clock.advance(5_000)
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^US 1$/)
  await band.unmount()
})

test('/aidw go sem demanda: a faixa aparece e mostra a demanda criada no meio do turno', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1', cwd: 'C:/www/site' })
  await $.session.start({ ...START('us-1'), cwd: 'C:/www/site' })
  let band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^AiDW$/)
  await has(band, /^sem demanda ainda$/)
  await band.unmount()
  // `aidw.py demand set` binds the new demand during the turn; no new message arrives
  f.files['C:/AiDW/state/sessions.json'] = JSON.stringify({ [SESSION]: { plugin: 'aidw', folder: `${STATE}/us-1` } })
  await f.clock.advance(5_000)
  band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^US 1$/)
  await band.unmount()
})

test('travas: variante fora da tabela e model sem pedido são recusados', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' })
  await $.session.start(START('us-1'))
  const wrong = await $.tool.call(delegation({ subagent_type: 'aidw:codificador-high' }))
  expect(why(wrong)).toContain('não está na tabela Agents and effort')
  const model = await $.tool.call({ ...delegation(), model: 'sonnet' })
  expect(why(model)).toContain('não passe `model`')
  expect(f.runs).toEqual([])
})

test('revisão de PR: os achados só informam', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'pr-7' })
  await $.session.start(START('pr-7'))
  // FINAL_REVIEW waits for you: the strip says so
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^Espera você$/)
  await band.unmount()
  // in a PR review, Tests and Review only has the comments: it opens on them, with no tab row
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-decide', props: PROPS_PANE })
  expect(await pane.find({ key: 'tab-comments' })).toBeUndefined()
  await has(pane, /^Isto quebra o contrato\.$/)
  await has(pane, /Comentário na PR 7/)
  for (const key of ['pa-R1-01', 'pp-R1-01', 'pr-decision', 'ap-unica-sim']) expect(await pane.find({ key })).toBeUndefined()
  await pane.unmount()
})

test('revisão de PR com triagem: comentários por PR, só informativos', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'pr-8' })
  await $.session.start(START('pr-8'))
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'Pane', requestId: 'aidw-decide', props: PROPS_PANE })
  // opens on "To decide": only C2; the published one shows under All, with the round 2 situation
  await has(pane, /^a modal reaparece a cada recarga$/)
  expect(await pane.find({ type: 'Text', text: /resolvido na r2/ })).toBeUndefined()
  await pane.press({ key: 'pt-all' })
  await has(pane, /^publicado \(thread 1\), resolvido na r2$/)
  await has(pane, /^junta R1-01 · B1-01$/)
  // publishing and approving the PR are decided in the chat
  expect(await pane.find({ type: 'Text', text: /^Aprovar a PR/ })).toBeUndefined()
  for (const key of ['pp-C2', 'ap-8-sim', 'pr-decision']) expect(await pane.find({ key })).toBeUndefined()
  await pane.unmount()
})

test('levantamento: pontos, estimativa e dúvidas', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'lv-9' })
  await $.session.start(START('lv-9'))
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'Pane', requestId: 'aidw-general', props: PROPS_PANE })
  // card × code and estimate are General blocks
  expect(await pane.find({ key: 'tab-code' })).toBeUndefined()
  await has(pane, /^aceitar CPF$/)
  await has(pane, /^5$/)
  expect(await pane.find({ key: 'post-levantamento' })).toBeUndefined()
  await pane.unmount()
  // in a survey the panel is the Questions one: it only informs, the answer is in the chat
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^Dúvidas/)
  await band.unmount()
  expect(JSON.stringify(await $.command.run({ command: 'review-tests', args: '' } as never))).toContain('painel Dúvidas aberto')
  const questions = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'Pane', requestId: 'aidw-decide', props: PROPS_PANE })
  await has(questions, /^Vale para PJ\?$/)
  expect(await questions.find({ key: 'duvida-D1' })).toBeUndefined()
  await questions.unmount()
})

test('contexto sem painel: a faixa aparece, o painel não abre e /painel explica', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1', panel: false })
  await $.session.start(START('us-1'))
  expect(f.opens).toBe(0)
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^US 1$/)
  await has(band, /^41%, 82k$/)
  expect(await band.find({ key: 'open-general' })).toBeUndefined() // no panel, no buttons
  await band.unmount()
  const r = await $.command.run({ command: 'panel', args: '' } as never)
  expect(JSON.stringify(r)).toContain('painel está desligado')
  expect(f.opens).toBe(0)
  // the locks remain: a variant outside the table is refused
  expect(why(await $.tool.call(delegation({ subagent_type: 'aidw:codificador-high' })))).toContain('não está na tabela')
})

test('o contexto é o da sessão: as opções do painel vêm do pacote dele, não do padrão', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' }) // the default context has the panel on
  f.files['C:/AiDW/.aidw/contexts/no-context/runtime.json'] = JSON.stringify({ panel: false })
  f.files['C:/AiDW/state/sessions.json'] = JSON.stringify({
    [SESSION]: { plugin: 'aidw', folder: `${STATE}/us-1`, context: null },
  })
  await $.session.start(START('us-1'))
  expect(f.opens).toBe(0)
  expect(JSON.stringify(await $.command.run({ command: 'panel', args: '' } as never))).toContain('painel está desligado')
  // bound to another context that has no package yet: the default's options
  f.files['C:/AiDW/state/sessions.json'] = JSON.stringify({
    [SESSION]: { plugin: 'aidw', folder: `${STATE}/us-1`, context: 'acme' },
  })
  await $.prompt.submit({ text: 'segue', origin: { kind: 'composer' } } as never)
  expect(JSON.stringify(await $.command.run({ command: 'panel', args: '' } as never))).not.toContain('painel está desligado')
})

test('faixa: o contexto da demanda em laranja, sem contexto em cinza, e o que espera você em azul', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'pr-7' })
  const bind = (context?: string | null) => {
    f.files['C:/AiDW/state/sessions.json'] = JSON.stringify({ [SESSION]: { plugin: 'aidw', folder: `${STATE}/pr-7`, context } })
  }
  const color = async (text: RegExp) => {
    await $.prompt.submit({ text: 'segue', origin: { kind: 'composer' } } as never)
    const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
    const found = (await band.find({ type: 'Text', text })) as { props?: { color?: string } } | undefined
    await band.unmount()
    return found?.props?.color
  }
  bind('acme')
  await $.session.start(START('pr-7'))
  expect(await color(/^Acme$/)).toBe('claude')
  expect(await color(/^Espera você$/)).toBe('suggestion')
  bind(null)
  expect(await color(/^Sem contexto$/)).toBe('inactive')
  expect(await color(/^Acme$/)).toBeUndefined()
  // a session that recorded no context: the default's, from runtime.json
  f.files['C:/AiDW/.aidw/runtime.json'] = JSON.stringify({ ...RUNTIME, context: 'padrao' })
  bind()
  expect(await color(/^Padrao$/)).toBe('claude')
})

test('fora do modo orquestrador, o mod não trava, não grava nem mostra nada', async ($, on) => {
  const f = fake(on, { orchestrating: false, demand: 'us-1' })
  await $.session.start(START('us-1'))
  const ran = await $.tool.call(delegation({ subagent_type: 'aidw:codificador-high' }))
  expect(why(ran)).toBe('')
  expect(f.runs).toEqual([])
  // the band hands the render to `next`: nothing of the AiDW is drawn (the harness's own default may draw, or throw
  // "no implementation for ui.render" in older Claude Code versions)
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
    .catch((err: Error) => {
      expect(err.message).toMatch(/no implementation for ui.render/)
      return null
    })
  if (band) {
    expect(await band.find({ type: 'Text', text: /^US 1$/ })).toBeUndefined()
    expect(await band.find({ type: 'Text', text: /^Contexto$/ })).toBeUndefined()
    expect(await band.find({ key: 'open-general' })).toBeUndefined()
    await band.unmount()
  }
})

test('um Agent fora do AiDW passa direto', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' })
  await $.session.start(START('us-1'))
  const ran = await $.tool.call({ tool: 'Agent', description: 'x', prompt: 'Find the config loader' })
  expect(f.runs).toEqual([])
  expect(ran.context ?? []).toEqual([])
})

const TURN = (cacheRead: number) => ({
  answer: 'ok', durationMs: 5_000, isAborted: false, turnId: 't1', reason: 'answer' as const,
  usage: { model: 'claude-opus-5-5', input_tokens: 3, output_tokens: 700, cache_read_input_tokens: cacheRead, cache_creation_input_tokens: 10_000 },
})

const IDLE = 50 * 60_000

test('fim de turno parado: grava o turno do orquestrador e compacta uma vez depois de 50 min', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'pr-7', contextTokens: 300_000 })
  const compactions: string[] = []
  on('session.compact', ($, e) => {
    compactions.push(e.instructions ?? '')
    return { messages: [{ role: 'user', text: 'resumo da conversa', toolUses: [] }] as never, tokensBefore: 300_000, tokensAfter: 40_000 }
  })
  await $.session.start(START('pr-7'))
  await $.turn.complete(TURN(290_000))
  const rec = f.runs.find(a => a.includes('record') && a.includes('--orchestrator')) ?? []
  for (const [flag, value] of [['--demand', `${STATE}/pr-7`], ['--session', SESSION], ['--model', 'claude-opus-5-5'], ['--cache-read', '290000'], ['--cache-write', '10000'], ['--output', '700'], ['--step', 'FINAL_REVIEW']] as const) {
    expect(rec[rec.indexOf(flag) + 1]).toBe(value)
  }
  await f.clock.advance(IDLE - 1_000)
  expect(compactions).toEqual([]) // the time has not passed yet
  await f.clock.advance(1_000)
  expect(compactions.length).toBe(1)
  expect(compactions[0]).toContain('FINAL_REVIEW')
  expect(f.toasts).toEqual([]) // compacts silently: no notice
  await f.clock.advance(IDLE)
  expect(compactions.length).toBe(1) // only once per pause
})

test('mensagem nova antes dos 50 min: não compacta', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1', contextTokens: 300_000 })
  const compactions: string[] = []
  on('session.compact', ($, e) => {
    compactions.push(e.instructions ?? '')
    return { messages: [] }
  })
  await $.session.start(START('us-1'))
  await $.turn.complete(TURN(290_000))
  await f.clock.advance(IDLE / 2)
  await $.prompt.submit({ text: 'segue', origin: { kind: 'composer' } } as never)
  await f.clock.advance(IDLE)
  expect(compactions).toEqual([])
})

test('contexto pequeno parado: não compacta', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1', contextTokens: 60_000 })
  const compactions: string[] = []
  on('session.compact', ($, e) => {
    compactions.push(e.instructions ?? '')
    return { messages: [] }
  })
  await $.session.start(START('us-1'))
  await $.turn.complete(TURN(55_000))
  await f.clock.advance(IDLE)
  expect(compactions).toEqual([])
})

test('agente em segundo plano: grava o contexto da última resposta, não a soma do turno', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1', background: true })
  // three subagent answers; the cache read grows with each one (real case of m-900245: plan reviewer r1)
  const steps = [
    { input_tokens: 3, cache_creation_input_tokens: 10_000, cache_read_input_tokens: 20_000, output_tokens: 500 },
    { input_tokens: 2, cache_creation_input_tokens: 5_000, cache_read_input_tokens: 120_000, output_tokens: 800 },
    { input_tokens: 1, cache_creation_input_tokens: 1_500, cache_read_input_tokens: 240_000, output_tokens: 596 },
  ]
  on('turn.step', async function* ($, e) {
    return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'tool_use' as const, usage: { model: 'claude-sonnet-5-5', ...steps[e.index]! } }
  })
  const read = { tool_use_id: 'r', tool: 'Read', input: {} }
  on('session.messages', ($, e) => ({
    value: e.agentId === 'bg1'
      ? [
          { role: 'user' as const, text: 'Tarefa', toolUses: [] },
          { role: 'assistant' as const, text: '', toolUses: [read, read] },
          { role: 'assistant' as const, text: '', toolUses: [read] },
          { role: 'assistant' as const, text: 'pronto', toolUses: [] },
        ]
      : [],
  }))
  const rows: string[] = []
  on('session.append', ($, e, next) => {
    rows.push(JSON.stringify(e.message.content))
    return next(e)
  })
  await $.session.start(START('us-1'))
  await $.tool.call(delegation()) // the Agent answers async_launched (fake with background)
  expect(f.runs).toEqual([]) // only records when the agent ends

  for (const [index] of steps.entries()) {
    const stream = $.turn.step({ turnId: 'bt', index, model: 'claude-sonnet-5-5', messageCount: 1 + index, agentId: 'bg1' })
    for await (const _ of stream) void _
    await stream.result
  }
  // the strip shows the agent as a card: name, model and effort, label and the tokens of the last answer
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^Codificador$/)
  await has(band, /^Opus medium$/)
  await has(band, /^rota$/)
  await has(band, /^242k, /)
  await band.unmount()
  const sum = steps.reduce((n, u) => n + u.input_tokens + u.cache_creation_input_tokens + u.cache_read_input_tokens + u.output_tokens, 0)
  await $.turn.complete({
    answer: 'pronto\n{"state": "plan_review_changes_requested"}', durationMs: 508_448, isAborted: false, turnId: 'bt', reason: 'answer',
    agentId: 'bg1', usage: { model: 'claude-sonnet-5-5', input_tokens: 6, output_tokens: 1_896, cache_read_input_tokens: 380_000, cache_creation_input_tokens: 16_500 },
  })
  expect(f.runs.length).toBe(1)
  const argv = f.runs[0] ?? []
  for (const [flag, value] of [
    ['--agent', 'aidw:codificador'], ['--label', 'rota'], ['--tokens', '242097'], ['--tool-uses', '3'],
    ['--duration-ms', '508448'], ['--state', 'plan_review_changes_requested'],
    // the US$ cost: the sum of the three subagent answers, at their model
    ['--usage-model', 'claude-sonnet-5-5'], ['--input', '6'], ['--cache-write', '16500'], ['--cache-read', '380000'],
    ['--output', '1896'],
  ] as const) {
    expect(argv[argv.indexOf(flag) + 1]).toBe(value)
  }
  expect(argv).not.toContain(String(sum))
  expect(rows.some(r => r.includes('delegação registrada') && r.includes('## Codificador - claude-opus Medium'))).toBe(true)

  // the same agent resumed (SendMessage) does not record again
  await $.turn.complete({ answer: 'ok', durationMs: 1_000, isAborted: false, turnId: 'bt2', reason: 'answer', agentId: 'bg1' })
  expect(f.runs.length).toBe(1)
})

test('filtro de segredos no resultado das ferramentas (o session.append pode não chegar: plugin da organização acima)', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'pr-7', toolText: 'appsettings: Server=a;Password=SuperSecreta1;' })
  on('ui.status', () => ({ value: undefined }))
  await $.session.start(START('pr-7'))
  const ran = await $.tool.call({ tool: 'Bash', command: 'type appsettings.json' } as never)
  const out = JSON.stringify(ran)
  expect(out).not.toContain('SuperSecreta1')
  expect(out).toContain('segredo ocultado: Password, 13 caracteres')
})

test('filtro de segredos também no resultado com erro: volta como erro, filtrado', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'pr-7', toolError: 'Exception: Server=a;Pass' + 'word=SuperSecreta1;' })
  on('ui.status', () => ({ value: undefined }))
  await $.session.start(START('pr-7'))
  const ran = await $.tool.call({ tool: 'Bash', command: 'dotnet run' } as never)
  const out = JSON.stringify(ran)
  expect(out).not.toContain('SuperSecreta1')
  expect(ran.deny).toContain('segredo ocultado: Password, 13 caracteres')
})

test('record: um aviso antes do JSON não perde o header nem pede registro de novo', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'us-1', stdoutPrefix: 'aviso: algo\n' })
  await $.session.start(START('us-1'))
  const ran = await $.tool.call(delegation())
  const context = (ran.context ?? []).join('\n')
  expect(context).toContain('## Codificador - claude-opus Medium')
  expect(context).not.toContain('não conseguiu registrar')
})

test('depois de uma compactação, o estado da demanda vai com a próxima mensagem', async ($, on) => {
  const opts = { orchestrating: true, demand: 'pr-7', contextTokens: 180_000 }
  const f = fake(on, opts)
  await $.session.start(START('pr-7'))
  const say = (text: string) => $.prompt.submit({ text, origin: { kind: 'composer' } } as never)
  await say('segue')
  expect(f.contexts.at(-1)).not.toContain('Pasta da demanda')
  // /compact (or the native one): the context drops below half, and the note goes once
  opts.contextTokens = 30_000
  await say('continua')
  expect(f.contexts.at(-1)).toContain('Pasta da demanda')
  await say('e agora?')
  expect(f.contexts.at(-1)).not.toContain('Pasta da demanda')
})

test('faixa: o contexto é a % da janela de compactação, como no medidor do app', async ($, on) => {
  const opts = { orchestrating: true, demand: 'us-1', contextTokens: 100_000, compactAt: 120_000 }
  fake(on, opts)
  await $.session.start(START('us-1'))
  let band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^83%, 100k$/)
  await band.unmount()
  // pushed by the engine without the breakdown: the window already read still counts
  await $.session.measure({ context: { window: 200_000, tokens: 108_000, percent: 54 }, rateLimits: [], changed: ['context'] } as never)
  band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^90%, 108k$/)
  await band.unmount()
  // another model, another window: read again
  opts.compactAt = 160_000
  await $.session.measure({ context: { window: 1_000_000, tokens: 100_000, percent: 10 }, rateLimits: [], changed: ['context'] } as never)
  band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^63%, 100k$/)
  await band.unmount()
})

test('faixa ao vivo: o contexto anda a cada resposta do orquestrador e com o session.measure', async ($, on) => {
  const opts = { orchestrating: true, demand: 'us-1', contextTokens: 82_000 }
  fake(on, opts)
  on('turn.step', async function* ($, e) {
    return {
      turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'tool_use' as const,
      usage: { model: 'claude-opus-5-5', input_tokens: 1, cache_creation_input_tokens: 0, cache_read_input_tokens: 120_000, output_tokens: 10 },
    }
  })
  await $.session.start(START('us-1'))
  // a main chat answer mid-turn: the strip already shows the new context
  opts.contextTokens = 120_000
  const stream = $.turn.step({ turnId: 't', index: 0, model: 'claude-opus-5-5', messageCount: 1 })
  for await (const _ of stream) void _
  await stream.result
  let band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^41%, 120k$/)
  await band.unmount()
  // the engine pushes the usage (a plan window went up one point): the strip follows without reading anything
  await $.session.measure({
    context: { window: 200_000, tokens: 150_000, percent: 75 },
    rateLimits: [{ kind: 'seven_day', percentUsed: 59 }, { kind: 'five_hour', percentUsed: 92, resetsAt: '2026-10-14T16:40:00Z' }],
    changed: ['context', 'rateLimits'],
  } as never)
  band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^75%, 150k$/)
  await has(band, /^59%$/)
  await band.unmount()
})

test('uso do OpenCode: aparece ao passar o mouse no consumo; com os agentes nativos, nada', async ($, on) => {
  const f = fake(on, {
    orchestrating: true, demand: 'us-1',
    providersUsage: providersJson([providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      usage: {
        windows: {
          '5h': { percent: 80, resetsAt: '2026-10-14T16:40:00Z' },
          '7d': { percent: 1, resetsAt: '' },
          '30d': { percent: 0, resetsAt: '' },
        },
        error: '',
        tokens: { today: { tokens: 12_900_000, calls: 139 }, week: { tokens: 31_000_000, calls: 298 } },
      },
    })]),
  })
  await $.session.start(START('us-1'))
  const mounted = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'AbovePrompt', props: PROPS_BAND })
  const before = await mounted()
  expect(await before.find({ type: 'Text', text: /^OpenCode$/ })).toBeUndefined()
  await before.unmount()
  await f.clock.advance(5_000)
  const band = await mounted()
  for (const text of [/^80%$/, /^Renovação$/, /^Mês$/, /^0%$/, /^12\.9M tokens$/, /^31\.0M tokens$/]) await has(band, text)
  // what the app needs to open it: hidden, right under the keyed usage box, with neither a `key` nor a hover `scope`
  type Node = { type?: string; props?: Record<string, unknown>; hover?: Record<string, unknown>; children?: (Node | string)[] }
  const all = (n: Node | string): Node[] => (typeof n === 'string' ? [] : [n, ...(n.children ?? []).flatMap(all)])
  const box = all((await band.drawn()) as Node).find(n => n.props?.key === 'usage')
  const card = box?.children?.find((n): n is Node => typeof n !== 'string' && n.props?.position === 'absolute')
  expect(card?.props?.display).toBe('none')
  expect(card?.hover).toEqual({ display: 'flex' })
  expect(card?.props?.key).toBeUndefined()
  await band.unmount()
})

test('faixa: hover com todos os provedores ligados e aviso a partir de 75%', async ($, on) => {
  const providers = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex', { active: true, state: 'on' }),
    providerRow('antigravity', 'Antigravity', { active: true, state: 'on' }),
  ])
  const usage = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      usage: {
        windows: { '5h': { percent: 10, resetsAt: '' }, '7d': { percent: 80, resetsAt: '' }, '30d': { percent: 20, resetsAt: '' } },
        tokens: { today: { tokens: 1500, calls: 2 }, week: { tokens: 9500, calls: 9 } },
      },
    }),
    providerRow('codex', 'Codex', {
      active: true, state: 'on',
      usage: { windows: { '5h': { percent: 82, resetsAt: '' }, '7d': { percent: 40, resetsAt: '' } } },
    }),
    providerRow('antigravity', 'Antigravity', {
      active: true, state: 'on',
      usage: { windows: {}, error: 'not signed in' },
    }),
  ])
  const f = fake(on, { orchestrating: true, demand: 'us-1', providers, providersUsage: usage })
  await $.session.start(START('us-1'))
  await f.clock.advance(5_000)
  await flush()
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'AbovePrompt', props: PROPS_BAND })
  for (const text of [/^OpenCode Go$/, /^Codex$/, /^Antigravity$/, /^2k tokens$/, /^10k tokens$/, /^sem login$/]) await has(band, text)
  // worst window of each provider on the band line only from 75%
  await has(band, /^Codex 5h 82%$/)
  await has(band, /^OpenCode 7d 80%$/)
  expect(await band.findAll({ type: 'Text', text: /^Renovação$/ })).toHaveLength(1)
  type Node = { type?: string; props?: Record<string, unknown>; hover?: Record<string, unknown>; children?: (Node | string)[] }
  const all = (n: Node | string): Node[] => (typeof n === 'string' ? [] : [n, ...(n.children ?? []).flatMap(all)])
  const box = all((await band.drawn()) as Node).find(n => n.props?.key === 'usage')
  const card = box?.children?.find((n): n is Node => typeof n !== 'string' && n.props?.position === 'absolute')
  expect(card?.props?.display).toBe('none')
  expect(card?.hover).toEqual({ display: 'flex' })
  expect(card?.props?.key).toBeUndefined()
  await band.unmount()
})

test('faixa: aviso de provedor só a partir de 75% e com a cor de level', async ($, on) => {
  const providers = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('codex', 'Codex', { active: true, state: 'on' }),
    providerRow('antigravity', 'Antigravity', { active: true, state: 'on' }),
  ])
  const usage = providersJson([
    providerRow('codex', 'Codex', {
      active: true, state: 'on',
      usage: { windows: { '5h': { percent: 74, resetsAt: '' }, '7d': { percent: 60, resetsAt: '' } } },
    }),
    providerRow('antigravity', 'Antigravity', {
      active: true, state: 'on',
      usage: { windows: { '5h': { percent: 75, resetsAt: '' } } },
    }),
  ])
  const f = fake(on, { orchestrating: true, demand: 'us-1', providers, providersUsage: usage })
  await $.session.start(START('us-1'))
  await f.clock.advance(5_000)
  await flush()
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'AbovePrompt', props: PROPS_BAND })
  expect(await band.find({ type: 'Text', text: /Codex .*74%/ })).toBeUndefined()
  await has(band, /^Antigravity 5h 75%$/)
  const warning = await band.find({ type: 'Text', text: /^Antigravity 5h 75%$/ })
  expect(warning?.props?.color).toBe(C.amber)
  await band.unmount()
})

test('faixa ao vivo: o Write de um agente e um arquivo mudado no disco relêem a demanda', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' })
  const DEMAND = `${STATE}/us-1/demand.json`
  const withStep = (step: string) => JSON.stringify({ ...JSON.parse(f.files[DEMAND] ?? '{}'), step })
  const waiting = async () => {
    const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
    const found = (await band.find({ type: 'Text', text: /espera você/i })) !== undefined
    await band.unmount()
    return found
  }
  await $.session.start(START('us-1'))
  expect(await waiting()).toBe(false) // CODER_FIX: it is the agent's turn

  // an agent writes in the demand folder: re-read right away
  f.files[DEMAND] = withStep('USER_REVIEW')
  await $.tool.call({ tool: 'Write', file_path: DEMAND, content: f.files[DEMAND] } as never)
  expect(await waiting()).toBe(true)

  // a Write outside the demand folder does not re-read
  f.files[DEMAND] = withStep('CODER_FIX')
  await $.tool.call({ tool: 'Write', file_path: 'C:/wt/us-1/repo/a.ts', content: 'x' } as never)
  expect(await waiting()).toBe(true)

  // the clock sees the file changed (outside the tools) and re-reads
  await f.clock.advance(5_000)
  expect(await waiting()).toBe(false)
})

test('language: without [ui] language the strip, the panel and the messages are in English', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'pr-7', language: null })
  await $.session.start(START('pr-7'))
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^Context$/)
  await has(band, /^Waits for you$/)
  expect(await band.find({ type: 'Text', text: /espera você/i })).toBeUndefined()
  await band.unmount()
  expect(JSON.stringify(await $.command.run({ command: 'panel', args: 'comments' } as never))).toContain('Tests and Review panel opened')
  // the delegation lock speaks English too
  expect(why(await $.tool.call(delegation({ subagent_type: 'aidw:codificador-high' })))).toContain('is not in the Agents and effort table')
  expect(f.runs).toEqual([])
})

test('language: [ui] language = "pt" (any pt tag) gives pt-BR', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'pr-7', language: 'pt' })
  await $.session.start(START('pr-7'))
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^Espera você$/)
  await band.unmount()
})

test('new English file names and headings: plan, metrics, review, triage and test script', async ($, on) => {
  fake(on, { orchestrating: true, demand: 'us-2', language: 'en' })
  await $.session.start(START('us-2'))
  // an English delegation prompt (`Task:` / `Demand folder:`) is recorded with the label from `task-<agent>-<topic>.md`
  const ran = await $.tool.call({
    tool: 'Agent', description: 'Code the route', subagent_type: 'aidw:codificador',
    prompt: `Task: ${STATE}/us-2/task-codificador-route.md. Demand folder: ${STATE}/us-2.`,
  })
  expect((ran.context ?? []).join('\n')).toContain('delegation recorded')
  const general = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-general', props: PROPS_PANE })
  await has(general, /^Fast route$/)
  await has(general, /^opens the route$/)
  await has(general, /step 5 of 11/)
  await general.unmount()
  const metrics = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-metrics', props: PROPS_PANE })
  await has(metrics, /^117k$/)
  await metrics.unmount()
  const decide = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-decide', props: PROPS_PANE })
  await decide.press({ key: 'tab-review' })
  await decide.press({ key: 'dt-kept' })
  await has(decide, /^bad name$/)
  await has(decide, /^Decision: kept$/)
  await decide.press({ key: 'tab-manual' })
  await has(decide, /^Next · T2$/)
  await decide.unmount()
})

test('plano v4: trava do mod valida chamada contra routes.json e repassa model/effort ao record', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-2', language: 'en' })
  f.files['C:/AiDW/.aidw/runtime.json'] = JSON.stringify({
    ...RUNTIME,
    route_mode: true,
    variants: { planejador: ['planejador'], codificador: ['codificador'], revisor: ['revisor'] },
    agents: {
      orchestrator: { name: 'orchestrator', enabled: true },
      planner: { name: 'planejador', enabled: true, model: 'sonnet', effort: 'high' },
      coder: { name: 'codificador', display: 'Codificador', enabled: true, model: 'sonnet', effort: 'high' },
      reviewer: { name: 'revisor', enabled: true, model: 'sonnet', effort: 'high' },
    },
  })
  await $.session.start(START('us-2'))
  const call = (over: Record<string, unknown> = {}) => ({
    tool: 'Agent' as const,
    description: 'Code E1',
    subagent_type: 'aidw:codificador',
    prompt: `Task: ${STATE}/us-2/plan-us-2.md. Demand folder: ${STATE}/us-2.`,
    ...over,
  })
  // without routes.json → refused
  expect(why(await $.tool.call(call({ model: 'opus', effort: 'medium' } as never)))).toContain('aidw.py route --role coder')
  expect(f.runs).toEqual([])

  // write routes.json choosing opus + medium for complex delivery
  f.files[`${STATE}/us-2/routes.json`] = JSON.stringify({
    active: { coder: { role: 'coder', agent: 'codificador', level: 'complex', model: 'opus', model_id: 'opus', effort: 'medium' } },
  })
  // mismatched model → refused
  expect(why(await $.tool.call(call({ model: 'sonnet', effort: 'medium' } as never)))).toContain('model `sonnet` does not match')
  // matching model + effort → passes and forwards --model / --effort to aidw.py record
  const ran = await $.tool.call(call({ model: 'opus', effort: 'medium' } as never))
  expect(why(ran)).toBe('')
  expect(f.runs.length).toBe(1)
  const argv = f.runs[0] ?? []
  expect(argv[argv.indexOf('--model') + 1]).toBe('opus')
  expect(argv[argv.indexOf('--effort') + 1]).toBe('medium')
})

test('DeepSeek: o agente da CLI aparece na faixa enquanto trabalha e some no fim; as falhas ficam nas Métricas', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' })
  await $.session.start(START('us-1'))
  const live = `${STATE}/us-1/worker-live-42.json`
  const write = (beat: number) => {
    f.files[live] = JSON.stringify({
      agent: 'dev', display: 'Dev', label: 'task-coder-E1', model_id: 'opencode-go/deepseek-v4.1-flash', effort: 'high',
      started_ms: beat, beat_ms: beat, tokens: 42_000, action: { kind: 'edit', target: 'calc.py' },
    })
  }
  const mounted = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  write(f.clock.now())
  await f.clock.advance(5_000)
  const band = await mounted()
  await has(band, /^DeepSeek v4\.1 Flash high$/)
  await has(band, /^editou calc\.py$/)
  await has(band, /^42k, /)
  await band.unmount()

  // killed run: the beat stopped, the card goes away with the file still there
  await f.clock.advance(60_000)
  const dead = await mounted()
  expect(await dead.find({ type: 'Text', text: /DeepSeek/ })).toBeUndefined()
  await dead.unmount()

  // back at work, then the run ends: the file is gone
  write(f.clock.now())
  await f.clock.advance(5_000)
  delete f.files[live]
  f.files[`${STATE}/us-1/worker-runs.jsonl`] = [1, 2]
    .map(n => JSON.stringify({ role: 'coder', agent: 'Dev', delivery: 'E1', model_id: 'opencode-go/deepseek-v4.1-flash', ok: false, error: 'provider down', failures: n, limit: 2 }))
    .join('\n')
  await f.clock.advance(5_000)
  const gone = await mounted()
  expect(await gone.find({ type: 'Text', text: /DeepSeek/ })).toBeUndefined()
  await gone.unmount()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-metrics', props: PROPS_PANE })
  await has(pane, /^Falhas dos provedores$/)
  await has(pane, /2 seguidas · a próxima vai para o Max/)
  await has(pane, /^provider down$/)
  await pane.unmount()
})

test('provedores: painel sem demanda, comando /providers e botão na faixa', async ($, on) => {
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex'),
    providerRow('antigravity', 'Antigravity', { state: 'not_installed', reason: 'not installed: agy not found in PATH' }),
  ])
  const f = fake(on, { orchestrating: false, demand: 'us-1', providers: list, providersUsage: providersJson([]) })
  await $.session.start(START('us-1'))
  // opened directly (a restored pane, without the command): the draw marks it due and the next clock event reads it
  let pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await f.clock.advance(1)
  await flush()
  await pane.unmount()
  pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  expect(await pane.find({ type: 'Text', text: /sempre ligado/ })).toBeUndefined()
  expect(await pane.find({ type: 'Text', text: /Quem faz o quê/ })).toBeUndefined()
  await pane.unmount()
  const before = f.opens
  const ran = await $.command.run({ command: 'providers', args: '' } as never)
  expect(JSON.stringify(ran)).toContain('painel Provedores aberto')
  expect(f.opens).toBe(before + 1)
  await flush()
  pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  expect(await pane.find({ type: 'Text', text: /sempre ligado/ })).toBeUndefined()
  await has(pane, /^não instalado$/)
  expect(await pane.find({ key: 'provider-claude' })).toBeUndefined()
  expect(await pane.find({ key: 'provider-opencode' })).toBeDefined()
  expect(await pane.find({ key: 'provider-codex' })).toBeDefined()
  expect(await pane.find({ key: 'provider-antigravity' })).toBeUndefined()
  await pane.unmount()
})

test('provedores: desenho dos estados, funções e cotas', async ($, on) => {
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex'),
    providerRow('antigravity', 'Antigravity', { state: 'not_installed', reason: 'not installed: agy not found in PATH' }),
  ])
  const opts = {
    orchestrating: true, demand: 'us-1', providers: list, providersUsage: providersJson([]),
  }
  const f = fake(on, opts)
  const now = f.clock.now()
  opts.providersUsage = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      usage: {
        windows: {
          '5h': { percent: 12, resetsAt: new Date(now + 2 * 3600_000).toISOString() },
          '7d': { percent: 84, resetsAt: '' },
          '30d': { percent: 30, resetsAt: '' },
        },
        error: '',
        tokens: { today: { tokens: 12_900_000, calls: 139 }, week: { tokens: 31_000_000, calls: 298 } },
      },
    }),
    providerRow('codex', 'Codex'),
    providerRow('antigravity', 'Antigravity', { state: 'not_installed', reason: 'not installed: agy not found in PATH' }),
  ])
  await $.session.start(START('us-1'))
  const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  const opened = f.opens
  await band.press({ key: 'open-providers' })
  expect(f.opens).toBe(opened + 1)
  await band.unmount()
  await flush()

  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await has(pane, /^orquestrar, planejar e revisar$/)
  await has(pane, /^sem função$/)
  expect(await pane.find({ type: 'Text', text: /sempre ligado/ })).toBeUndefined()
  await has(pane, /^não instalado$/)
  await has(pane, /^Mês$/)
  await has(pane, /^91%$/)
  await has(pane, /^58%$/)
  await has(pane, /^12%$/)
  await has(pane, /^84%$/)
  await has(pane, /^30%$/)
  await has(pane, /^2h00$/)
  await has(pane, /^Hoje$/)
  await has(pane, /^Últimos 7 dias$/)
  await has(pane, /^12\.9M tokens$/)
  await has(pane, /^31\.0M tokens$/)
  expect(await pane.find({ key: 'provider-opencode' })).toBeDefined()
  expect(await pane.find({ key: 'provider-codex' })).toBeDefined()
  expect(await pane.find({ key: 'provider-claude' })).toBeUndefined()
  expect(await pane.find({ key: 'provider-antigravity' })).toBeUndefined()
  await pane.unmount()
})

test('provedores: bloqueado pelo contexto e ligado sem o CLI mostram o motivo e Desligar', async ($, on) => {
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { state: 'blocked', reason: 'blocked by context x' }),
    providerRow('codex', 'Codex', { active: true, state: 'not_installed', reason: 'not installed: codex not found in PATH' }),
    providerRow('antigravity', 'Antigravity', { state: 'not_installed', reason: 'not installed: agy not found in PATH' }),
  ])
  const usage = providersJson([
    providerRow('codex', 'Codex', {
      active: true, state: 'not_installed', reason: 'not installed: codex not found in PATH',
      usage: { windows: {}, error: 'not installed' },
    }),
  ])
  const f = fake(on, { orchestrating: false, demand: 'us-1', providers: list, providersUsage: usage })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await has(pane, /^bloqueado pelo contexto$/)
  await has(pane, /^não instalado$/)
  await has(pane, /^not installed: codex not found in PATH$/)
  await has(pane, /^cota indisponível · não instalado$/)
  expect(await pane.find({ key: 'provider-codex' })).toBeDefined()
  expect(await pane.find({ key: 'provider-opencode' })).toBeUndefined()
  expect(await pane.find({ key: 'provider-antigravity' })).toBeUndefined()
  await pane.unmount()
})

test('provedores: consultando na primeira vez sem esperar pela cota', async ($, on) => {
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
  ])
  let resolveUsage: ((value: unknown) => void) | undefined
  const pending = new Promise((resolve) => { resolveUsage = resolve })
  const f = fake(on, {
    orchestrating: true, demand: 'us-1', providers: list,
    onProcess: argv => {
      if (argv.includes('providers') && argv.includes('--usage')) return pending
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await has(pane, /^consultando…$/)
  await pane.unmount()
  resolveUsage?.(proc(providersJson([
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      usage: { windows: { '5h': { percent: 22, resetsAt: '' } }, error: '' },
    }),
  ])))
  await flush()
  const after = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await has(after, /^22%$/)
  await after.unmount()
})

test('provedores: cota ausente mostra o motivo e o OpenCode ainda mostra os tokens', async ($, on) => {
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex', { active: true, state: 'on' }),
  ])
  const usage = providersJson([
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      usage: { windows: {}, error: 'timed out', tokens: { today: { tokens: 1500, calls: 2 }, week: { tokens: 9500, calls: 9 } } },
    }),
    providerRow('codex', 'Codex', { active: true, state: 'on', usage: { windows: {}, error: 'not signed in' } }),
  ])
  const f = fake(on, { orchestrating: true, demand: 'us-1', providers: list, providersUsage: usage })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await has(pane, /^cota indisponível · demorou demais para responder$/)
  await has(pane, /^cota indisponível · sem login$/)
  await has(pane, /^Hoje$/)
  await has(pane, /^2k tokens$/)
  await has(pane, /^10k tokens$/)
  await pane.unmount()
})

test('provedores: clique em ligar chama o comando uma vez, mostra … e aplica a resposta; duplo clique não dispara dois', async ($, on) => {
  const initial = [
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode'),
    providerRow('codex', 'Codex'),
    providerRow('antigravity', 'Antigravity'),
  ]
  const updated = [
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode'),
    providerRow('codex', 'Codex', { active: true, state: 'on' }),
    providerRow('antigravity', 'Antigravity'),
  ]
  let resolveAction: ((value: unknown) => void) | undefined
  const action = new Promise((resolve) => { resolveAction = resolve })
  const calls: (readonly string[])[] = []
  let usageCalls = 0
  const f = fake(on, {
    orchestrating: true, demand: 'us-1', providers: providersJson(initial), providersUsage: providersJson([]),
    onProcess: argv => {
      if (argv.includes('providers') && (argv.includes('on') || argv.includes('off'))) {
        calls.push([...argv])
        return action
      }
      if (argv.includes('providers') && argv.includes('--usage')) usageCalls += 1
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  const label = async (pane: Awaited<ReturnType<typeof mount>>) => {
    const node = (await pane.find({ key: 'provider-codex' })) as { text?: string; props?: { label?: string } } | undefined
    return node?.text ?? node?.props?.label ?? ''
  }
  let pane = await mount()
  const usageBefore = usageCalls
  await pane.press({ key: 'provider-codex' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toEqual([['python', 'C:/AiDW/aidw.py', 'providers', 'on', 'codex', '--json']])
  // while it runs, the button shows … and a second click does not start another command
  await pane.unmount()
  pane = await mount()
  expect(await label(pane)).toContain('…')
  await pane.press({ key: 'provider-codex' })
  await flush()
  expect(calls.length).toBe(1)
  resolveAction?.(proc(providersJson(updated)))
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  pane = await mount()
  expect(await label(pane)).toContain('Desligar')
  expect(usageCalls).toBeGreaterThan(usageBefore)
  await pane.unmount()
})

test('provedores: falha mostra o motivo na linha do provedor até a próxima ação', async ($, on) => {
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode'),
    providerRow('codex', 'Codex'),
    providerRow('antigravity', 'Antigravity'),
  ])
  const f = fake(on, {
    orchestrating: true, demand: 'us-1', providers: list, providersUsage: providersJson([]),
    onProcess: argv => {
      if (argv.includes('providers') && (argv.includes('on') || argv.includes('off'))) {
        return proc(providersJson(JSON.parse(list).providers, 'not logged in: run `codex login`'), 1)
      }
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  let pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await pane.press({ key: 'provider-codex' })
  await flush()
  await pane.unmount()
  pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await has(pane, /^not logged in: run `codex login`$/)
  // the next action (refresh) clears the error
  await pane.press({ key: 'refresh' })
  await flush()
  await pane.unmount()
  pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  expect(await pane.find({ type: 'Text', text: /not logged in/ })).toBeUndefined()
  await pane.unmount()
})

test('provedores: consultas de cota não se sobrepõem', async ($, on) => {
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
  ])
  const usage = providersJson([
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      usage: { windows: { '5h': { percent: 5, resetsAt: '' } }, error: '' },
    }),
  ])
  const pending: ((value: unknown) => void)[] = []
  let active = 0
  let maxActive = 0
  let usageCalls = 0
  const f = fake(on, {
    orchestrating: true, demand: 'us-1', providers: list,
    onProcess: argv => {
      if (argv.includes('providers') && argv.includes('--usage')) {
        usageCalls += 1
        active += 1
        maxActive = Math.max(maxActive, active)
        return new Promise((resolve) => pending.push(value => { active -= 1; resolve(value) }))
      }
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await flush()
  expect(usageCalls).toBe(1)
  await pane.press({ key: 'refresh' })
  await flush()
  await f.clock.advance(1)
  await flush()
  expect(usageCalls).toBe(1)
  expect(maxActive).toBe(1)
  pending[0]?.(proc(usage))
  await flush()
  await f.clock.advance(1)
  await flush()
  expect(usageCalls).toBe(2)
  expect(maxActive).toBe(1)
  pending[1]?.(proc(usage))
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
})

test('provedores: cards em grade, Claude laranja sem botão, desligado apagado e funções atuais', async ($, on) => {
  const functions = [
    { name: 'code', provider: 'opencode', options: ['claude', 'opencode', 'codex'] },
    { name: 'research', provider: 'claude', options: ['claude', 'antigravity'] },
  ]
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex'),
    providerRow('antigravity', 'Antigravity'),
  ], '', functions)
  const f = fake(on, { orchestrating: false, demand: 'us-1', providers: list, providersUsage: providersJson([]) })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  expect(await pane.find({ key: 'provider-claude' })).toBeUndefined()
  expect(await pane.find({ type: 'Text', text: /sempre ligado/ })).toBeUndefined()
  await has(pane, /^orquestrar, planejar e revisar, pesquisar na web$/)
  await has(pane, /^escrever o código$/)
  type Node = { type?: string; props?: Record<string, unknown>; hover?: Record<string, unknown>; children?: (Node | string)[] }
  const all = (n: Node | string): Node[] => (typeof n === 'string' ? [] : [n, ...(n.children ?? []).flatMap(all)])
  const nodes = all((await pane.drawn()) as Node)
  const card = (name: string) => nodes.find(n => n.props?.key === `provider-section-${name}`)
  expect(card('claude')?.props?.borderStyle).toBe('round')
  expect(card('claude')?.props?.borderColor).toBe(C.claude)
  expect(card('opencode')?.props?.borderStyle).toBe('round')
  expect(card('opencode')?.props?.borderColor).toBe(C.line)
  expect(card('codex')?.props?.borderColor).toBe(C.line)
  expect(card('claude')?.props?.width).toBe(78)
  const grid = nodes.find(n => n.props?.key === 'providers-grid')
  expect(grid?.props?.flexWrap).toBe('wrap')
  expect((await pane.find({ type: 'Text', text: /^Codex$/ }))?.props?.color).toBe(C.dim)
  expect((await pane.find({ type: 'Text', text: /^OpenCode$/ }))?.props?.color).toBeUndefined()
  await pane.unmount()
  // narrow panel: one column
  const narrow = await $.ui.mount({
    plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers',
    props: { ...PROPS_PANE, bodyColumns: 60 },
  })
  const narrowNodes = all((await narrow.drawn()) as Node)
  expect(narrowNodes.find(n => n.props?.key === 'provider-section-claude')?.props?.width).toBe('100%')
  await narrow.unmount()
  const desktop = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await has(desktop, /^Quem faz o quê$/)
  await desktop.unmount()
})

test('provedores: quem faz o quê, rótulos e opções (inclusive ligar e ninguém)', async ($, on) => {
  const functions = [
    { name: 'explore', provider: 'opencode', options: ['claude', 'opencode', 'codex', 'antigravity'] },
    { name: 'code', provider: 'opencode', options: ['claude', 'opencode', 'codex'] },
    { name: 'docs', provider: 'opencode', options: ['claude', 'opencode', 'codex'] },
    { name: 'tests', provider: 'opencode', options: ['claude', 'opencode', 'codex'] },
    { name: 'research', provider: 'claude', options: ['claude', 'antigravity'] },
    { name: 'second_opinion', provider: 'none', options: ['none', 'codex', 'antigravity'] },
  ]
  const list = providersJson([
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex'),
    providerRow('antigravity', 'Antigravity'),
  ], '', functions)
  const f = fake(on, { orchestrating: false, demand: 'us-1', providers: list, providersUsage: providersJson([]) })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  for (const label of [
    /^Quem faz o quê$/, /^Orquestrar, planejar e revisar$/, /^Explorar o código$/, /^Escrever o código$/,
    /^Documentar$/, /^Massa e testes automáticos$/, /^Pesquisar na web$/, /^Segunda opinião na revisão$/,
  ]) await has(pane, label)
  const code = await pane.find({ key: 'function-code' })
  expect(code?.props?.value).toBe('opencode')
  expect((code?.props?.options as { value: string; label: string }[]).map(o => [o.value, o.label])).toEqual([
    ['claude', 'Claude'], ['opencode', 'OpenCode'], ['codex', 'Codex (ligar)'],
  ])
  const opinion = await pane.find({ key: 'function-second_opinion' })
  expect(opinion?.props?.value).toBe('none')
  expect((opinion?.props?.options as { value: string; label: string }[]).map(o => [o.value, o.label])).toEqual([
    ['none', 'Ninguém'], ['codex', 'Codex (ligar)'], ['antigravity', 'Antigravity (ligar)'],
  ])
  await pane.unmount()
})

test('provedores: seletor chama assign uma vez, mostra … durante a ação e aplica a resposta', async ($, on) => {
  const functions = [{ name: 'code', provider: 'opencode', options: ['claude', 'opencode', 'codex'] }]
  const initialRows = [
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex'),
  ]
  const updatedRows = [
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex', { active: true, state: 'on' }),
  ]
  const updatedFunctions = [{ name: 'code', provider: 'codex', options: ['claude', 'opencode', 'codex'] }]
  const initial = providersJson(initialRows, '', functions)
  const updated = providersJson(updatedRows, '', updatedFunctions)
  let currentUsage = providersJson(initialRows, '', functions)
  let resolveAction: ((value: unknown) => void) | undefined
  const action = new Promise((resolve) => { resolveAction = resolve })
  const calls: (readonly string[])[] = []
  let usageCalls = 0
  const f = fake(on, {
    orchestrating: false, demand: 'us-1', providers: initial,
    providersUsage: currentUsage,
    onProcess: argv => {
      if (argv.includes('providers') && argv.includes('assign')) {
        calls.push([...argv])
        return action
      }
      if (argv.includes('providers') && argv.includes('--usage')) {
        usageCalls += 1
        return proc(currentUsage)
      }
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  let pane = await mount()
  // choosing the current value calls nothing
  await pane.select({ key: 'function-code', value: 'opencode' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toEqual([])
  const usageBefore = usageCalls
  await pane.select({ key: 'function-code', value: 'codex' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toEqual([['python', 'C:/AiDW/aidw.py', 'providers', 'assign', 'code', 'codex', '--json']])
  // while it runs, the selector becomes … and another click is ignored
  await pane.unmount()
  pane = await mount()
  expect(await pane.find({ key: 'function-code' })).toBeUndefined()
  await has(pane, /^…$/)
  await pane.press({ key: 'provider-opencode' })
  await flush()
  expect(calls.length).toBe(1)
  currentUsage = updated
  resolveAction?.(proc(updated))
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  pane = await mount()
  expect((await pane.find({ key: 'function-code' }))?.props?.value).toBe('codex')
  expect(usageCalls).toBeGreaterThan(usageBefore)
  await pane.unmount()
})

test('provedores: falha do assign mostra o motivo na linha da função e mantém o valor real', async ($, on) => {
  const functions = [{ name: 'code', provider: 'opencode', options: ['claude', 'opencode', 'codex'] }]
  const rows = [
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex'),
  ]
  const list = providersJson(rows, '', functions)
  const f = fake(on, {
    orchestrating: false, demand: 'us-1', providers: list, providersUsage: providersJson(rows, '', functions),
    onProcess: argv => {
      if (argv.includes('providers') && argv.includes('assign')) {
        return proc(providersJson(rows, 'not logged in: run `codex login`', functions), 1)
      }
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  let pane = await mount()
  await pane.select({ key: 'function-code', value: 'codex' })
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  pane = await mount()
  await has(pane, /^not logged in: run `codex login`$/)
  const error = await pane.find({ type: 'Text', text: /^not logged in: run `codex login`$/ })
  expect(error?.props?.color).toBe(C.red)
  expect((await pane.find({ key: 'function-code' }))?.props?.value).toBe('opencode')
  await pane.press({ key: 'refresh' })
  await flush()
  await pane.unmount()
  pane = await mount()
  expect(await pane.find({ type: 'Text', text: /not logged in/ })).toBeUndefined()
  await pane.unmount()
})

test('provedores: cotas leem Codex e Antigravity e desligar tira do hover', async ($, on) => {
  const functions = [{ name: 'code', provider: 'opencode', options: ['claude', 'opencode', 'codex'] }]
  const activeRows = [
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex', { active: true, state: 'on' }),
    providerRow('antigravity', 'Antigravity', { active: true, state: 'on' }),
  ]
  const offRows = activeRows.map(p => (p.name === 'codex' ? providerRow('codex', 'Codex') : p))
  const usage = providersJson([
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      usage: { windows: { '5h': { percent: 10, resetsAt: '' }, '7d': { percent: 20, resetsAt: '' }, '30d': { percent: 30, resetsAt: '' } }, tokens: { today: { tokens: 100, calls: 1 }, week: { tokens: 900, calls: 9 } } },
    }),
    providerRow('codex', 'Codex', { active: true, state: 'on', usage: { windows: { '5h': { percent: 82, resetsAt: '' } } } }),
    providerRow('antigravity', 'Antigravity', { active: true, state: 'on', usage: { windows: { '7d': { percent: 40, resetsAt: '' } } } }),
  ])
  let usageCalls = 0
  const f = fake(on, {
    orchestrating: true, demand: 'us-1',
    providers: providersJson(activeRows, '', functions),
    providersUsage: usage,
    onProcess: argv => {
      if (argv.includes('providers') && argv.includes('--usage')) usageCalls += 1
      if (argv.includes('providers') && argv.includes('off') && argv.includes('codex')) {
        return proc(providersJson(offRows, '', functions))
      }
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await f.clock.advance(5_000)
  await flush()
  expect(usageCalls).toBeGreaterThan(0)
  const mountBand = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'AbovePrompt', props: PROPS_BAND })
  let band = await mountBand()
  await has(band, /^Codex$/)
  await has(band, /^Antigravity$/)
  await band.unmount()
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  await pane.press({ key: 'provider-codex' })
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  band = await mountBand()
  expect(await band.find({ type: 'Text', text: /^Codex$/ })).toBeUndefined()
  expect(await band.find({ type: 'Text', text: /^Codex 5h 82%$/ })).toBeUndefined()
  await has(band, /^Antigravity$/)
  await has(band, /^OpenCode Go$/)
  await band.unmount()
})

test('provedores: seletor de modelo chama uma vez com os argumentos certos; valor atual não chama', async ($, on) => {
  const rows = [
    providerRow('claude', 'Claude', {
      active: true, state: 'on',
      families: [{ family: 'sonnet', label: 'Sonnet', model_id: 'sonnet' }],
    }),
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      families: [
        { family: 'kimi-pro-fast', label: 'Kimi Pro Fast', model_id: 'opencode-go/kimi-k3.1-pro-fast' },
        { family: 'deepseek-flash', label: 'DeepSeek Flash', model_id: 'opencode-go/deepseek-v4.1-flash' },
      ],
    }),
    providerRow('codex', 'Codex'),
  ]
  const functions = [{ name: 'code', provider: 'opencode', options: ['claude', 'opencode', 'codex'], model: 'kimi-pro-fast' }]
  const updatedFunctions = [{ ...functions[0], model: 'deepseek-flash' }]
  const initial = providersJson(rows, '', functions)
  const updated = providersJson(rows, '', updatedFunctions)
  let resolveAction: ((value: unknown) => void) | undefined
  const action = new Promise((resolve) => { resolveAction = resolve })
  const calls: (readonly string[])[] = []
  const f = fake(on, {
    orchestrating: false, demand: 'us-1', providers: initial, providersUsage: providersJson([]),
    onProcess: argv => {
      if (argv.includes('providers') && argv.includes('model')) {
        calls.push([...argv])
        return action
      }
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  let pane = await mount()
  const model = await pane.find({ key: 'model-code' })
  expect(model?.props?.value).toBe('kimi-pro-fast')
  expect((model?.props?.options as { value: string; label: string }[]).map(o => [o.value, o.label])).toEqual([
    ['auto', 'Automático'], ['kimi-pro-fast', 'Kimi Pro Fast'], ['deepseek-flash', 'DeepSeek Flash'],
  ])
  const id = await pane.find({ type: 'Text', text: /^opencode-go\/kimi-k3\.1-pro-fast$/ })
  expect(id?.props?.color).toBe(C.dim)
  expect(id?.props?.size).toBe('footnote')
  await pane.select({ key: 'model-code', value: 'kimi-pro-fast' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toEqual([])
  await pane.select({ key: 'model-code', value: 'deepseek-flash' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toEqual([['python', 'C:/AiDW/aidw.py', 'providers', 'model', 'code', 'deepseek-flash', '--provider', 'opencode', '--json']])
  await pane.unmount()
  pane = await mount()
  expect(await pane.find({ key: 'model-code' })).toBeUndefined()
  await has(pane, /^…$/)
  await pane.press({ key: 'provider-codex' })
  await flush()
  expect(calls.length).toBe(1)
  resolveAction?.(proc(updated))
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  pane = await mount()
  expect((await pane.find({ key: 'model-code' }))?.props?.value).toBe('deepseek-flash')
  await has(pane, /^opencode-go\/deepseek-v4\.1-flash$/)
  await pane.unmount()
})

test('provedores: falha do seletor de modelo mostra o motivo na linha da função e mantém o valor real', async ($, on) => {
  const rows = [
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      families: [
        { family: 'kimi-pro-fast', label: 'Kimi Pro Fast', model_id: 'opencode-go/kimi-k3.1-pro-fast' },
        { family: 'deepseek-flash', label: 'DeepSeek Flash', model_id: 'opencode-go/deepseek-v4.1-flash' },
      ],
    }),
  ]
  const functions = [{ name: 'code', provider: 'opencode', options: ['opencode'], model: 'kimi-pro-fast' }]
  const list = providersJson(rows, '', functions)
  const f = fake(on, {
    orchestrating: false, demand: 'us-1', providers: list, providersUsage: list,
    onProcess: argv => {
      if (argv.includes('providers') && argv.includes('model')) {
        return proc(providersJson(rows, 'modelo fora do ar', functions), 1)
      }
      return undefined
    },
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  let pane = await mount()
  await pane.select({ key: 'model-code', value: 'deepseek-flash' })
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  pane = await mount()
  const error = await pane.find({ type: 'Text', text: /^modelo fora do ar$/ })
  expect(error?.props?.color).toBe(C.red)
  expect((await pane.find({ key: 'model-code' }))?.props?.value).toBe('kimi-pro-fast')
  await pane.unmount()
})

test('provedores: escolha indisponível, sem famílias e ninguém no seletor de modelo', async ($, on) => {
  const rows = [
    providerRow('claude', 'Claude', {
      active: true, state: 'on',
      families: [{ family: 'opus', label: 'Opus', model_id: 'opus' }],
    }),
    providerRow('codex', 'Codex', { families: [] }),
  ]
  const functions = [
    { name: 'docs', provider: 'claude', options: ['claude'], model: 'haiku' },
    { name: 'code', provider: 'codex', options: ['codex'], model: 'auto' },
    { name: 'second_opinion', provider: 'none', options: ['none', 'codex'], model: 'auto' },
  ]
  const f = fake(on, {
    orchestrating: false, demand: 'us-1', providers: providersJson(rows, '', functions), providersUsage: providersJson([]),
  })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  const docs = await pane.find({ key: 'model-docs' })
  expect(docs?.props?.value).toBe('haiku')
  expect((docs?.props?.options as { value: string; label: string }[]).map(o => [o.value, o.label])).toEqual([
    ['auto', 'Automático'], ['opus', 'Opus'], ['haiku', 'haiku (indisponível)'],
  ])
  expect(await pane.find({ key: 'model-code' })).toBeUndefined()
  await has(pane, /^Automático$/)
  expect(await pane.find({ key: 'model-second_opinion' })).toBeUndefined()
  // unavailable family has no model_id to show below the row
  expect(await pane.find({ type: 'Text', text: /^haiku$/ })).toBeUndefined()
  await pane.unmount()
})

test('provedores: cada estado de versão no cartão, modelos novos e a última checagem', async ($, on) => {
  const opts = {
    orchestrating: false, demand: 'us-1', providers: providersJson([]), providersUsage: providersJson([]),
  }
  const f = fake(on, opts)
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  let pane = await mount()
  const reload = async (rows: unknown[]) => {
    opts.providers = providersJson(rows)
    await pane.press({ key: 'refresh' })
    await flush()
    await f.clock.advance(1)
    await pane.unmount()
    pane = await mount()
  }
  const version = (installed: string, latest: string, state: string, message = '', at = '2026-12-26T22:40:00') =>
    ({ installed, latest, state, message, at })
  await reload([
    providerRow('codex', 'Codex', { version: version('0.179.0', '0.180.0', 'available', '', '2026-12-26T21:10:00'), new_models: ['gpt-6.2-terra'] }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on', version: version('1.0.0', '1.0.0', 'current', '', '2026-12-26T22:40:00'), new_models: ['m1', 'm2', 'm3'] }),
  ])
  await has(pane, /^0\.179\.0 → 0\.180\.0$/)
  expect(await pane.find({ key: 'update-codex' })).toBeDefined()
  expect((await pane.find({ type: 'Text', text: /^novo: gpt-6\.2-terra$/ }))?.props?.color).toBe(C.blue)
  await has(pane, /^novo: m1, m2 \+1$/)
  await has(pane, /^Última checagem: 22:40$/)

  await reload([providerRow('codex', 'Codex', { version: version('0.179.0', '0.180.0', 'waiting') })])
  await has(pane, /^0\.179\.0$/)
  await has(pane, /^atualiza quando não estiver em uso$/)
  expect(await pane.find({ key: 'update-codex' })).toBeUndefined()

  await reload([providerRow('codex', 'Codex', { version: version('0.179.0', '0.200.0', 'major', 'atualização principal: faça manualmente') })])
  await has(pane, /^0\.179\.0 → 0\.200\.0$/)
  expect((await pane.find({ type: 'Text', text: /^atualização principal: faça manualmente$/ }))?.props?.color).toBe(C.amber)
  expect(await pane.find({ key: 'update-codex' })).toBeUndefined()

  await reload([providerRow('codex', 'Codex', { version: version('0.179.0', '0.180.0', 'error', 'sem resposta do npm') })])
  await has(pane, /^0\.179\.0$/)
  const errorLine = await pane.find({ type: 'Text', text: /^sem resposta do npm$/ })
  expect(errorLine?.props?.color).toBe(C.dim)
  expect(await pane.find({ key: 'update-codex' })).toBeDefined()

  await reload([providerRow('antigravity', 'Antigravity', { active: false, state: 'off', version: version('0.4.2', '', 'unknown', '', '2026-12-26T21:10:00') })])
  await has(pane, /^0\.4\.2$/)
  expect(await pane.find({ key: 'update-antigravity' })).toBeDefined()
  expect((await pane.find({ type: 'Text', text: /^Antigravity$/ }))?.props?.color).toBe(C.dim)
  await has(pane, /^Última checagem: 21:10$/)

  await reload([providerRow('claude', 'Claude', { active: true, state: 'on', version: version('2.1.0', '2.1.0', 'self') })])
  await has(pane, /^2\.1\.0$/)
  expect(await pane.find({ key: 'update-claude' })).toBeUndefined()

  for (const state of ['current', 'updated']) {
    await reload([providerRow('codex', 'Codex', { version: version('0.180.0', '0.180.0', state) })])
    await has(pane, /^0\.180\.0$/)
    expect(await pane.find({ key: 'update-codex' })).toBeUndefined()
  }

  await reload([providerRow('codex', 'Codex', { version: null })])
  expect(await pane.find({ key: 'version-codex' })).toBeUndefined()
  expect(await pane.find({ key: 'update-codex' })).toBeUndefined()
  expect((await pane.find({ key: 'updates-check' }))?.props?.label).toBe('Checar agora')
  await pane.unmount()
})

test('provedores: Atualizar chama updates run, mostra atualizando…, não bloqueia o painel e relê a lista', async ($, on) => {
  const rows = [
    providerRow('codex', 'Codex', {
      version: { installed: '0.179.0', latest: '0.180.0', state: 'available', message: '', at: '2026-12-26T22:40:00' },
    }),
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      version: { installed: '1.0.0', latest: '1.0.0', state: 'current', message: '', at: '2026-12-26T22:40:00' },
    }),
  ]
  const updatedRows = [
    providerRow('codex', 'Codex', {
      version: { installed: '0.180.0', latest: '0.180.0', state: 'current', message: '', at: '2026-12-26T22:50:00' },
    }),
    rows[1],
  ]
  let resolveUpdate: ((value: unknown) => void) | undefined
  const updateAction = new Promise((resolve) => { resolveUpdate = resolve })
  const calls: (readonly string[])[] = []
  const opts = {
    orchestrating: false, demand: 'us-1', providers: providersJson(rows), providersUsage: providersJson([]),
    onProcess: (argv: readonly string[]) => {
      if (argv.includes('updates') && argv.includes('run')) {
        calls.push([...argv])
        return updateAction
      }
      if (argv.includes('providers') && (argv.includes('on') || argv.includes('off')) && argv.includes('codex')) {
        calls.push([...argv])
        return proc(providersJson(rows))
      }
      return undefined
    },
  }
  const f = fake(on, opts)
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  let pane = await mount()
  expect((await pane.find({ key: 'update-codex' }))?.props?.label).toBe('Atualizar')
  await pane.press({ key: 'update-codex' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toEqual([['python', 'C:/AiDW/aidw.py', 'updates', 'run', '--provider', 'codex', '--json']])
  await pane.unmount()
  pane = await mount()
  await has(pane, /^atualizando…$/)
  expect(await pane.find({ key: 'update-codex' })).toBeUndefined()
  // another action is not blocked while the update runs
  await pane.press({ key: 'provider-codex' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toHaveLength(2)
  expect(calls[1]?.[3]).toBe('on')
  opts.providers = providersJson(updatedRows)
  resolveUpdate?.(proc(JSON.stringify({ providers: {}, error: '' })))
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  pane = await mount()
  await has(pane, /^0\.180\.0$/)
  expect(await pane.find({ key: 'update-codex' })).toBeUndefined()
  expect(await pane.find({ type: 'Text', text: /atualizando/ })).toBeUndefined()
  expect(calls.filter(c => c.includes('run'))).toHaveLength(1)
  await pane.unmount()
})

test('provedores: Checar agora chama updates check e relê a lista', async ($, on) => {
  const rows = [
    providerRow('codex', 'Codex', {
      version: { installed: '0.180.0', latest: '0.180.0', state: 'current', message: '', at: '2026-12-26T22:40:00' },
    }),
  ]
  const updatedRows = [
    providerRow('codex', 'Codex', {
      version: { installed: '0.180.0', latest: '0.180.0', state: 'current', message: '', at: '2026-12-26T23:05:00' },
    }),
  ]
  let resolveCheck: ((value: unknown) => void) | undefined
  const checkAction = new Promise((resolve) => { resolveCheck = resolve })
  const calls: (readonly string[])[] = []
  const opts = {
    orchestrating: false, demand: 'us-1', providers: providersJson(rows), providersUsage: providersJson([]),
    onProcess: (argv: readonly string[]) => {
      if (argv.includes('updates') && argv.includes('check')) {
        calls.push([...argv])
        return checkAction
      }
      return undefined
    },
  }
  const f = fake(on, opts)
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const mount = async () => $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  let pane = await mount()
  await has(pane, /^Última checagem: 22:40$/)
  await pane.press({ key: 'updates-check' })
  await flush()
  await f.clock.advance(1)
  expect(calls).toEqual([['python', 'C:/AiDW/aidw.py', 'updates', 'check', '--json']])
  await pane.unmount()
  pane = await mount()
  expect((await pane.find({ key: 'updates-check' }))?.props?.label).toBe('…')
  opts.providers = providersJson(updatedRows)
  resolveCheck?.(proc(JSON.stringify({ providers: {}, error: '' })))
  await flush()
  await f.clock.advance(1)
  await pane.unmount()
  pane = await mount()
  await has(pane, /^Última checagem: 23:05$/)
  expect((await pane.find({ key: 'updates-check' }))?.props?.label).toBe('Checar agora')
  await pane.unmount()
})

test('provedores: resposta antiga sem os campos desenha como hoje', async ($, on) => {
  const oldRows = [
    providerRow('claude', 'Claude', { active: true, state: 'on' }),
    providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
    providerRow('codex', 'Codex'),
  ]
  const oldFunctions = [{ name: 'code', provider: 'opencode', options: ['claude', 'opencode', 'codex'] }]
  fake(on, { orchestrating: false, demand: 'us-1', providers: providersJson(oldRows, '', oldFunctions), providersUsage: providersJson([]) })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  expect(await pane.find({ key: 'function-code' })).toBeDefined()
  expect(await pane.find({ key: 'model-code' })).toBeUndefined()
  for (const text of [/^Automático$/, /^novo:/, /^Última checagem:/]) {
    expect(await pane.find({ type: 'Text', text })).toBeUndefined()
  }
  expect(await pane.find({ key: 'update-codex' })).toBeUndefined()
  expect(await pane.find({ key: 'updates-check' })).toBeUndefined()
  await pane.unmount()
})

test('provedores: painel estreito desce os dois seletores para a linha de baixo do nome', async ($, on) => {
  const rows = [
    providerRow('opencode', 'OpenCode', {
      active: true, state: 'on',
      families: [
        { family: 'kimi-pro-fast', label: 'Kimi Pro Fast', model_id: 'opencode-go/kimi-k3.1-pro-fast' },
        { family: 'deepseek-flash', label: 'DeepSeek Flash', model_id: 'opencode-go/deepseek-v4.1-flash' },
      ],
    }),
  ]
  const functions = [{ name: 'code', provider: 'opencode', options: ['opencode'], model: 'kimi-pro-fast' }]
  fake(on, { orchestrating: false, demand: 'us-1', providers: providersJson(rows, '', functions), providersUsage: providersJson([]) })
  await $.session.start(START('us-1'))
  await $.command.run({ command: 'providers', args: '' } as never)
  await flush()
  type Node = { type?: string; props?: Record<string, unknown>; children?: (Node | string)[] }
  const all = (n: Node | string): Node[] => (typeof n === 'string' ? [] : [n, ...(n.children ?? []).flatMap(all)])
  const wide = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers', props: PROPS_PANE })
  expect(await wide.find({ key: 'function-code' })).toBeDefined()
  expect(await wide.find({ key: 'model-code' })).toBeDefined()
  const wideNodes = all((await wide.drawn()) as Node)
  expect(wideNodes.find(n => n.props?.key === 'fn-line-code')?.props?.flexDirection).toBe('row')
  expect(wideNodes.find(n => n.props?.key === 'fn-controls-code')?.props?.flexWrap).toBe('wrap')
  await wide.unmount()
  const narrow = await $.ui.mount({
    plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-providers',
    props: { ...PROPS_PANE, bodyColumns: 60 },
  })
  expect(await narrow.find({ key: 'function-code' })).toBeDefined()
  expect(await narrow.find({ key: 'model-code' })).toBeDefined()
  const narrowNodes = all((await narrow.drawn()) as Node)
  expect(narrowNodes.find(n => n.props?.key === 'fn-line-code')?.props?.flexDirection).toBe('column')
  expect(narrowNodes.find(n => n.props?.key === 'fn-controls-code')?.props?.flexWrap).toBe('wrap')
  await narrow.unmount()
})

test('Métricas: falhas dos provedores com o provedor na linha; contagem até o Max só no OpenCode', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' })
  await $.session.start(START('us-1'))
  f.files[`${STATE}/us-1/worker-runs.jsonl`] = [
    { role: 'coder', agent: 'Dev', delivery: 'E1', provider: 'opencode', model_id: 'opencode-go/deepseek-v4.1-flash', ok: false, error: 'down', failures: 2, limit: 2 },
    { role: 'reviewer', agent: 'Rev', delivery: 'E2', provider: 'codex', model_id: 'gpt-6.2-sol', ok: false, error: 'quota', failures: 3, limit: 2 },
    { role: 'researcher', agent: 'Pesq', delivery: 'E3', provider: 'gemini', model_id: 'gemini-4-neon-medium', ok: false, error: 'search down', failures: 1, limit: 2 },
  ].map(line => JSON.stringify(line)).join('\n')
  await f.clock.advance(5_000)
  const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'Pane', requestId: 'aidw-metrics', props: PROPS_PANE })
  await has(pane, /^Falhas dos provedores$/)
  await has(pane, /^OpenCode · Dev · E1 · DeepSeek v4\.1 Flash · 1 execução$/)
  await has(pane, /^2 seguidas · a próxima vai para o Max$/)
  await has(pane, /^Codex · Rev · E2 · GPT-6\.2 Sol · 1 execução$/)
  await has(pane, /^3 falha\(s\) seguidas$/)
  await has(pane, /^Antigravity · Pesq · E3 · Gemini 4 Neon · 1 execução$/)
  await has(pane, /^1 falha\(s\) seguidas$/)
  await pane.unmount()
})

test('cards ao vivo: nomes legíveis dos modelos Codex e Google', async ($, on) => {
  const f = fake(on, { orchestrating: true, demand: 'us-1' })
  await $.session.start(START('us-1'))
  const live = `${STATE}/us-1/worker-live-42.json`
  const now = f.clock.now()
  f.files[live] = JSON.stringify({
    provider: 'codex', agent: 'dev', display: 'Dev', label: 'E1', model_id: 'gpt-6.2-sol', effort: 'high',
    started_ms: now, beat_ms: now, tokens: 4200, action: { kind: 'read', target: 'a.ts' },
  })
  await f.clock.advance(5_000)
  let band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^GPT-6\.2 Sol high$/)
  await band.unmount()
  const later = f.clock.now()
  f.files[live] = JSON.stringify({
    provider: 'gemini', agent: 'dev', display: 'Dev', label: 'E1', model_id: 'gemini-4-neon-medium', effort: 'medium',
    started_ms: later, beat_ms: later, tokens: 4200, action: { kind: 'web', target: 'docs' },
  })
  await f.clock.advance(5_000)
  band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'terminal', component: 'AbovePrompt', props: PROPS_BAND })
  await has(band, /^Gemini 4 Neon medium$/)
  expect(await band.find({ type: 'Text', text: /medium medium/ })).toBeUndefined()
  await band.unmount()
})

// the app's tree (tints, hairlines, full-width bars) is not the terminal's: each screen of each kind must be accepted
for (const [demand, texts] of [
  ['us-1', [/^Rota fast$/, /^Próximo · T2$/, /^117k$/]],
  ['pr-7', [/^troca o contrato$/]],
  ['pr-8', [/^a modal reaparece a cada recarga$/]],
  ['lv-9', [/^aceitar CPF$/, /^Vale para PJ\?$/]],
] as const) {
  test(`app: a faixa e os painéis de ${demand}`, async ($, on) => {
    const f = fake(on, { orchestrating: true, demand })
    const now = f.clock.now()
    f.files[`${STATE}/${demand}/worker-live-1.json`] = JSON.stringify({
      agent: 'dev', display: 'Dev', label: 'E1', model_id: 'opencode-go/deepseek-v4.1-flash', started_ms: now, beat_ms: now,
      action: { kind: 'read', target: 'a.ts' },
    })
    await $.session.start(START(demand))
    const band = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'AbovePrompt', props: PROPS_BAND })
    await has(band, /^leu a\.ts$/)
    await band.unmount()
    const missing = new Set<RegExp>(texts)
    for (const tab of ['', 'metrics', 'review', 'manual', 'comments', 'questions']) {
      if (tab) await $.command.run({ command: 'panel', args: tab } as never)
      for (const requestId of ['aidw-general', 'aidw-metrics', 'aidw-decide']) {
        const pane = await $.ui.mount({ plugin: 'aidw-mods', surface: 'desktop', component: 'Pane', requestId, props: PROPS_PANE })
        expect(await pane.find({ key: 'hdr' })).toBeDefined()
        for (const text of [...missing]) if (await pane.find({ type: 'Text', text })) missing.delete(text)
        await pane.unmount()
      }
    }
    expect([...missing]).toEqual([])
  })
}
