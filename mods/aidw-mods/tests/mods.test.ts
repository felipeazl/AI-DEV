import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

const STATE = 'C:/AiDW/contexts/x/demands'
const SESSION = 's-chat'
const RUNTIME = {
  state_dir: STATE,
  context: 'x',
  agents: {
    orchestrator: { name: 'orchestrator', enabled: true },
    coder: { name: 'coder', display: 'Coder', enabled: true, model: 'sonnet', effort: 'medium' },
    reviewer: { name: 'reviewer', display: 'Reviewer', enabled: true, model: 'sonnet', effort: 'medium' },
  },
}

/** One development demand, as v5 left it, and one PR review. */
const DEMANDS: Record<string, Record<string, string>> = {
  'us-1': {
    'demand.json': JSON.stringify({
      id: 'us-1', title: 'Fast route', step: 'MANUAL_TEST',
      history: [{ step: 'UNDERSTAND', at: '' }, { step: 'IMPLEMENT', at: '' }, { step: 'REVIEW', at: '' }, { step: 'MANUAL_TEST', at: '' }],
      repos: [{ repo: 'C:/p/Front', path: 'C:/wt/us-1/Front', branch: 'feature/1', base: 'origin/dev' }],
    }),
    'plan-us-1.md': '# Plan\n\n## Acceptance criteria\n- CA1: opens the route\n',
    'metrics.md': '| 2026-10-08 | coder | opus | medium | route | ok | 5 | 9s | 117,050 | — | — | — |\n',
    'routes.json': JSON.stringify({ active: { coder: { model: 'sonnet', model_id: 'claude-sonnet', effort: 'medium', method: 'native' } } }),
    'review-us-1-r1.md': '### R1-01 — IMPORTANTE — bug — `src/a.ts:10`\n**Problem:** bad name\n',
    'verification.json': JSON.stringify({
      at: '2026-12-30T10:00:00', ok: true, worktrees: [{
        repo: 'C:/p/Front', path: 'C:/wt/us-1/Front', tree: 'a', result: 'passed', reason: '',
        commands: [{ kind: 'test', command: 'npm test', exit_code: 0, duration_s: 72, log: 'x' }],
      }],
    }),
  },
  'pr-8': {
    'demand.json': JSON.stringify({ id: 'pr-8', step: 'FINAL_REVIEW', repos: [{ repo: 'C:/p/Api', path: 'C:/wt/pr-8/Api', pr: '8' }] }),
    'triage-pr-8-r1.md': [
      '## Comments', '| C | PR | Sev. | File:line | Source | Recommendation | Status |', '|---|---|---|---|---|---|---|',
      '| C1 | 8 | IMPORTANTE | `a.cs:1` | R1-01, B1-01 | publish | published (thread 1) |',
      '| C2 | 8 | DUVIDA | general | R1-D1 | ask | to decide |', '',
      '### C1 — sync call', '> Move it off the UI thread.', '', '### C2 — the modal shows again', '> Should it show again?',
    ].join('\n'),
  },
}

/** Outside Windows the engine takes `C:/…` as relative and puts the current folder in front: drop it. */
const norm = (path: string) => path.replace(/\\/g, '/').replace(/^.*\/(?=C:\/)/, '')
const PROPS_BAND = { hasSurvey: false, isWorking: false, maxRows: 4, bodyColumns: 160, scroll: { offset: 0, bodyRows: 4 }, view: {} }
const PROPS_PANE = { title: 'AiDW', isFocused: true, bodyColumns: 160, placement: 'dock' as const, scroll: { offset: 0, bodyRows: 40 }, view: {} }

const proc = (stdout: string) => ({ value: { exitCode: 0, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } })

/** A session driving `demand` (its folder is in the session registry), with the files above. */
function fake(on: On, demand: string, opts: { language?: string; toolText?: string; toolError?: string } = {}) {
  const files: Record<string, string> = {
    'C:/AiDW/.aidw/runtime.json': JSON.stringify(RUNTIME),
    ...(opts.language ? { 'C:/AiDW/aidw.config.toml': `[ui]\nlanguage = "${opts.language}"\n` } : {}),
    'C:/AiDW/state/sessions.json': JSON.stringify({ [SESSION]: { plugin: 'aidw', folder: `${STATE}/${demand}` } }),
  }
  for (const [id, entries] of Object.entries(DEMANDS)) {
    for (const [name, text] of Object.entries(entries)) files[`${STATE}/${id}/${name}`] = text
  }
  const out = { files, runs: [] as (readonly string[])[], clock: mock.clock(on) }
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('command.register', ($, e) => ({ value: { command: e.name } }))
  on('session.id', () => ({ value: SESSION }))
  on('session.cwd', () => ({ value: 'C:/AiDW' }))
  on('session.usage', () => ({
    value: {
      startedAt: 0,
      context: { percent: 41, tokens: 82_000, window: 200_000 },
      rateLimits: [{ kind: 'seven_day', percentUsed: 58 }],
    } as never,
  }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.close', () => ({ value: undefined }))
  on('ui.status', () => ({ value: undefined }))
  on('fs.read', ($, e) => {
    const text = files[norm(e.path)]
    return text === undefined ? { deny: `missing: ${e.path}` } : { value: text }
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
  on('prompt.submit', ($, e) => ({ text: e.text }))
  on('process.run', ($, e) => {
    out.runs.push(e.argv)
    return proc(`a warning\n${JSON.stringify({ header: '## Coder - claude-sonnet Medium', resumo: '1,000 tokens' })}`) as never
  })
  on('tool.call', ($, e) => opts.toolError !== undefined ? { isError: true as const, result: opts.toolError, text: opts.toolError } : ({
    result: {
      status: 'completed', agentId: 'a1', prompt: 'p',
      content: [{ type: 'text', text: opts.toolText ?? 'done\n{"state": "implementation_complete"}' }],
      totalTokens: 1000, totalToolUseCount: 5, totalDurationMs: 9000,
      usage: { input_tokens: 1, output_tokens: 1, cache_creation_input_tokens: 0, cache_read_input_tokens: 0, server_tool_use: null, service_tier: null, cache_creation: null },
    },
  }))
  return out
}

async function has(view: { find: (q: { type: 'Text'; text: RegExp }) => Promise<unknown> }, text: RegExp): Promise<void> {
  if ((await view.find({ type: 'Text', text })) === undefined) throw new Error(`not drawn: ${text}`)
}

const START = { cwd: 'C:/AiDW', surface: 'terminal' as const, isInteractive: true }
const BAND = { plugin: 'aidw-mods', surface: 'terminal' as const, component: 'AbovePrompt' as const, props: PROPS_BAND }
const pane = (view: string) => ({ plugin: 'aidw-mods', surface: 'desktop' as const, component: 'Pane' as const, requestId: `aidw-${view}`, props: PROPS_PANE })

test('secret filter on tool results, errors included', async ($, on) => {
  const opts: { toolText?: string; toolError?: string } = {}
  opts.toolError = 'Exception: Server=a;Pass' + 'word=SuperSecret1;'
  fake(on, 'us-1', opts)
  await $.session.start(START)
  const failed = await $.tool.call({ tool: 'Bash', command: 'dotnet run' } as never)
  expect(JSON.stringify(failed)).not.toContain('SuperSecret1')
  expect(failed.deny).toContain('secret hidden: Password, 12 characters')
  opts.toolError = undefined
  opts.toolText = 'appsettings: Server=a;Pass' + 'word=SuperSecret2;'
  const ran = await $.tool.call({ tool: 'Bash', command: 'type appsettings.json' } as never)
  expect(JSON.stringify(ran)).not.toContain('SuperSecret2')
  expect(JSON.stringify(ran)).toContain('secret hidden: Password, 12 characters')
})

test('automatic record: a delegation that passes the locks becomes a metrics line', async ($, on) => {
  const f = fake(on, 'us-1')
  await $.session.start(START)
  const call = {
    tool: 'Agent' as const, description: 'Code the route', subagent_type: 'aidw:coder',
    prompt: `Task: ${STATE}/us-1/task-coder-route.md. Demand folder: ${STATE}/us-1.`,
  }
  const refused = await $.tool.call({ ...call, model: 'opus' })
  expect(refused.deny ?? refused.text).toContain('does not match `aidw.py route`')
  expect(f.runs).toEqual([])
  const ran = await $.tool.call(call)
  expect(f.runs.length).toBe(1)
  const argv = f.runs[0] ?? []
  expect(argv.slice(1, 3)).toEqual(['C:/AiDW/aidw.py', 'record'])
  for (const [flag, value] of [['--agent', 'aidw:coder'], ['--label', 'route'], ['--model', 'sonnet'], ['--effort', 'medium'],
    ['--tokens', '1000'], ['--state', 'implementation_complete']] as const) {
    expect(argv[argv.indexOf(flag) + 1]).toBe(value)
  }
  // the warning before the JSON does not lose the header
  expect((ran.context ?? []).join('\n')).toContain('## Coder - claude-sonnet Medium')
})

test('the session finds its demand and follows the registry to another one', async ($, on) => {
  const f = fake(on, 'us-1')
  await $.session.start(START)
  let band = await $.ui.mount(BAND)
  await has(band, /^US 1$/)
  await band.unmount()
  f.files['C:/AiDW/state/sessions.json'] = JSON.stringify({ [SESSION]: { plugin: 'aidw', folder: `${STATE}/pr-8` } })
  await $.prompt.submit({ text: 'go on', origin: { kind: 'composer' } } as never)
  band = await $.ui.mount(BAND)
  await has(band, /^PR 8$/)
  await band.unmount()
})

test('strip: demand, step, context, waiting and the panel buttons, in pt-BR', async ($, on) => {
  fake(on, 'us-1', { language: 'pt-BR' })
  await $.session.start(START)
  const band = await $.ui.mount(BAND)
  await has(band, /^US 1$/)
  await has(band, /^Sua revisão$/)
  await has(band, /^Espera você$/)
  await has(band, /^41%, 82k$/)
  await has(band, /^58%$/)
  for (const key of ['open-general', 'open-metrics', 'open-decide', 'run-diff']) expect(await band.find({ key })).toBeDefined()
  await band.unmount()
})

test('General panel: step, criteria and the verification state', async ($, on) => {
  fake(on, 'us-1')
  await $.session.start(START)
  const general = await $.ui.mount(pane('general'))
  await has(general, /^Fast route$/)
  await has(general, /step 6 of 10/)
  await has(general, /^opens the route$/)
  await has(general, /^Verification$/)
  await has(general, /^passed$/)
  await general.unmount()
})

test('Metrics panel', async ($, on) => {
  fake(on, 'us-1')
  await $.session.start(START)
  const metrics = await $.ui.mount(pane('metrics'))
  await has(metrics, /^117k$/)
  await has(metrics, /^opus · medium$/)
  await metrics.unmount()
})

test('Tests and Review panel: findings and what verify ran', async ($, on) => {
  fake(on, 'us-1')
  await $.session.start(START)
  const decide = await $.ui.mount(pane('decide'))
  await has(decide, /^bad name$/)
  await has(decide, /^to decide$/)
  await decide.press({ key: 'tab-tests' })
  await has(decide, /^Front$/)
  await has(decide, /^test · npm test$/)
  await has(decide, /^exit 0$/)
  await has(decide, /^1m12s$/)
  await has(decide, /^ran /)
  await decide.unmount()
})

test('PR review panel: the comments of the triage', async ($, on) => {
  fake(on, 'pr-8')
  await $.session.start(START)
  const decide = await $.ui.mount(pane('decide'))
  await has(decide, /^the modal shows again$/)
  expect(await decide.find({ type: 'Text', text: /^sync call$/ })).toBeUndefined()
  await decide.press({ key: 'pt-all' })
  await has(decide, /^sync call$/)
  await has(decide, /^joins R1-01 · B1-01$/)
  await decide.unmount()
})
