import { expect, test } from 'claude-code/testing'

import { parseDelegations, parseOrchestrator } from '../hooks/aidw'
import {
  decisionOf,
  parseCardAsk,
  parseCardPoints,
  parseDoubts,
  parseEffort,
  parseEstimate,
  parsePoints,
  parsePrTriage,
  parseSplit,
  parseVerification,
  readDemand,
} from '../hooks/artifacts'
import { checkDelegation } from '../hooks/guards'
import type { DelegationCheck, Runtime } from '../hooks/guards'
import { setLang } from '../hooks/i18n'
import { redact, redactBlocks } from '../hooks/secrets'
import { buildSnapshot } from '../hooks/snapshot'

const snap = (id: string, step: string, texts: Record<string, string>) =>
  buildSnapshot({ dir: `/d/${id}`, demand: { id, step }, files: Object.keys(texts), texts })
const lines = (...l: string[]) => l.join('\n')

test('secret filter on text: hides the value, keeps the key, is idempotent and leaves placeholders', async () => {
  setLang('pt-BR')
  // the password goes in pieces so GitHub's secret scanner does not take the sample for a real secret
  const r = redact('Server=sql01;Database=App;User Id=app;Pass' + 'word=S3nh@Forte!;Encrypt=true')
  expect(r.text).toContain('Password=«segredo ocultado: Password, 11 caracteres»')
  expect(r.text).toContain('Server=sql01;Database=App;User Id=app;')
  expect(r.text).not.toContain('S3nh@Forte!')
  expect(r.hits).toEqual(['Password (11)'])
  const twice = redact(r.text)
  expect([twice.text, twice.hits]).toEqual([r.text, []])

  const jwt = ['eyJhbGciOiJIUzI1NiJ9', 'eyJzdWIiOiIxMjM0NTY3ODkwIn0', 'dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U'].join('.')
  const many = redact(lines(
    '"stringConexao": "Data Source=x;Password=abcdef"',
    'PERSONAL_ACCESS_TOKEN=abcdefghijklmnopqrstuvwxyz123456',
    'Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789',
    `token ${jwt}`,
  ))
  expect(many.text).not.toContain('abcdefghijklmnopqrstuvwxyz123456')
  expect(many.text).not.toContain('abcdefghijklmnopqrstuvwxyz0123456789')
  expect(many.text).not.toContain(jwt)
  expect(many.text).toContain('PERSONAL_ACCESS_TOKEN=«segredo ocultado: PERSONAL_ACCESS_TOKEN')
  expect(many.hits.length).toBeGreaterThan(3)

  for (const text of ['Password=${DB_PASSWORD};', '"password": "<senha>"', 'API_TOKEN=%API_TOKEN%', 'var password = request.Password;',
    'git commit 3f2a9c1d8e7b6a5f4e3d2c1b0a9f8e7d6c5b4a3f']) {
    expect(redact(text).hits).toEqual([])
  }
  const blocks = redactBlocks([{ type: 'tool_result', tool_use_id: 't1', content: [{ type: 'text', text: 'Pwd=supersecreto;' }] }])
  expect(JSON.stringify(blocks.content)).not.toContain('supersecreto')
  expect(JSON.stringify(blocks.content)).toContain('"tool_use_id":"t1"')
})

const RUNTIME: Runtime = {
  explorer: { role: 'explorer', enabled: true, model: 'haiku', effort: 'medium' },
  coder: { role: 'coder', enabled: true, model: 'sonnet', effort: 'medium' },
  reviewer: { role: 'reviewer', enabled: false, model: 'sonnet', effort: 'medium' },
}
const PROMPT = 'Task: /d/us-1/task-coder-a.md. Demand folder: /d/us-1.'
const ROUTE = { model: 'sonnet', model_id: 'claude-sonnet', effort: 'medium', method: 'native' }
const check = (over: Partial<DelegationCheck> = {}) =>
  checkDelegation({ subagentType: 'aidw:coder', prompt: PROMPT, route: ROUTE, runtime: RUNTIME, userPrompts: ['/aidw go 1'], ...over })

test('delegation locks accept the right call', async () => {
  setLang('en')
  for (const over of [
    {},
    { model: 'sonnet', effort: 'medium' },
    { route: { ...ROUTE, model: 'opus', effort: 'high' }, model: 'opus', effort: 'high' },
    // the user asked for another model
    { model: 'opus', effort: 'high', userPrompts: ['use Opus for the coder'] },
    // not an AiDW agent
    { subagentType: 'general-purpose', prompt: 'x', route: null },
  ]) {
    expect(check(over)).toBe(null)
  }
})

test('delegation locks refuse the wrong ones', async () => {
  setLang('en')
  const cases: [Partial<DelegationCheck>, string][] = [
    [{ prompt: 'Task: a.md.' }, 'the folder is missing'],
    [{ subagentType: 'aidw:planner' }, 'is not an AiDW agent'],
    [{ subagentType: 'aidw:coder-high' }, 'is not an AiDW agent'],
    [{ subagentType: 'aidw:reviewer' }, 'is off'],
    [{ prompt: PROMPT + ' x'.repeat(4000) }, 'by path'],
    [{ route: null }, 'aidw.py route --role coder'],
    [{ route: { ...ROUTE, method: 'inline' }, userPrompts: ['use the opus model'] }, 'runs in this chat'],
    [{ route: { ...ROUTE, method: 't3' } }, 'runs in T3 Code'],
    [{ model: 'opus' }, 'model `opus` does not match'],
    [{ effort: 'high' }, 'effort `high` does not match'],
    // omitting model and effort does not help when the route differs from the agent's default
    [{ route: { ...ROUTE, model: 'opus', model_id: 'opus' } }, 'model `sonnet` does not match'],
  ]
  for (const [over, why] of cases) expect(check(over)).toContain(why)
})

test('v5 steps of demand.json are read as v6 ones', async () => {
  const v5: [string, string][] = [['EXPLORE', 'UNDERSTAND'], ['PLAN_FIX', 'PLAN'], ['TEST_PLAN', 'IMPLEMENT'], ['TEST_ADJUST', 'IMPLEMENT'],
    ['CODER_FIX', 'IMPLEMENT'], ['TRIAGE', 'REVIEW'], ['TEST', 'USER_REVIEW'], ['MANUAL_TEST', 'USER_REVIEW'],
    ['FINAL_REVIEW', 'USER_REVIEW'], ['ESTIMATE', 'ANSWER'], ['PR', 'PR']]
  for (const [old, now] of v5) expect(readDemand({ step: old }).step).toBe(now)
  const history = (...s: string[]) => s.map(step => ({ step, at: '' }))
  const waiting = readDemand({ step: 'HUMAN_APPROVAL', history: history('TEST', 'MANUAL_TEST', 'REVIEW', 'HUMAN_APPROVAL') })
  expect([waiting.step, waiting.history?.map(h => h.step)]).toEqual(['REVIEW', ['USER_REVIEW', 'REVIEW']])
  expect(readDemand({ step: 'HUMAN_APPROVAL' }).step).toBe('USER_REVIEW')
})

test('plan format: criteria, rules and scenarios; the kind of the demand', async () => {
  const plan = lines('# Plan', '## Acceptance criteria', '- [ ] CA1: opens the route', '- CA2: shows the error',
    '## Business rules', '- RN1: IP in the 3rd position', '| CN1 | from the App | x |')
  const s = snap('us-1', 'PLAN_APPROVAL', { 'plan-us-1.md': plan })
  expect(s.criteria.map(c => `${c.id}:${c.kind}:${c.text}`)).toEqual([
    'CA1:CA:opens the route', 'CA2:CA:shows the error', 'RN1:RN:IP in the 3rd position', 'CN1:CN:from the App'])
  expect([s.kind, s.waiting]).toEqual(['development', 'the plan approval'])
  for (const [id, files, kind] of [
    ['ask-1', [], 'question'], ['inv-1', [], 'question'], ['exp-1', [], 'question'], ['card-1', [], 'planning'],
    ['ref-1', [], 'planning'], ['kb-review-1', [], 'planning'], ['us-1', ['survey-us-1.md'], 'planning'],
    ['us-1', ['survey-us-1.md', 'plan-us-1.md'], 'development'], ['pr-7', ['diff-pr7-App.patch'], 'pr-review'],
  ] as const) {
    expect(snap(id, 'UNDERSTAND', Object.fromEntries(files.map(f => [f, '']))).kind).toBe(kind)
  }
})

test('review and triage formats', async () => {
  setLang('en')
  const s = snap('us-1', 'REVIEW', {
    'review-us-1-r1.md': lines(
      '### R1-01 — IMPORTANTE — bug — src/a.ts:10', '**Before:**', '```ts', 'log(token)', '```', '**After:**', '```ts',
      'log(mask(token))', '```', '**Recommendation:** keep — the token leaks', '',
      '### R1-D1 — Which convention?', '- (a) Keep the repository one', '- (b) Follow the guideline', '**Recommendation:** (a).'),
    'review-us-1-r2.md': '### R1-01 — IMPORTANTE — status: fixed\n',
    'triage-us-1-r1.md': '| ID | Decision | Reason |\n|---|---|---|\n| R1-01 | keep | clearer |\n',
  })
  const [f, d, again] = s.findings
  expect([f?.severity, f?.category, f?.where, f?.before, f?.after, f?.decision, f?.status]).toEqual(
    ['IMPORTANTE', 'bug', 'src/a.ts:10', 'log(token)', 'log(mask(token))', 'kept', 'fixed in r2'])
  expect(f?.recommendation).toBe('keep — clearer')
  expect([d?.severity, d?.options, d?.recommendation, d?.decision]).toEqual(
    ['DUVIDA', ['(a) Keep the repository one', '(b) Follow the guideline'], '(a).', 'pending'])
  expect([f?.title, again?.title, again?.where]).toEqual(['the token leaks', 'the token leaks', 'src/a.ts:10'])
  expect([decisionOf('discard — out of scope'), decisionOf('user decides'), decisionOf('Corrigir')]).toEqual(['discarded', 'pending', 'kept'])

  // the PR review triage
  const pr = parsePrTriage(lines(
    '## Comments', '| C | PR | Sev. | File:line | Source | Recommendation | Status |', '|---|---|---|---|---|---|---|',
    '| C1 | 8 | IMPORTANTE | `a.cs:1` | R1-01, B1-01 | publish | published (thread 1) |',
    '| C2 | 8 | DUVIDA | general | R1-D1 | ask | to decide |', '',
    '### C1 — sync call', '> Move it off the UI thread.', '', '## Outside the PRs', '- S1: filter.', '', '## Published', '- C1: PR 8.'))
  expect(pr?.comments.map(c => [c.id, c.severity, c.where, c.origins.join('+'), c.published, c.title, c.draft])).toEqual([
    ['C1', 'IMPORTANTE', 'a.cs:1', 'R1-01+B1-01', true, 'sync call', 'Move it off the UI thread.'],
    ['C2', 'DUVIDA', 'general', 'R1-D1', false, '', ''],
  ])
  expect(pr?.outside).toBe('- S1: filter.')
})

test('survey, points and open questions formats', async () => {
  const survey = lines(
    '# Survey', '**Estimate:** 8 SP · 11–16 h · complexity High · confidence low', '',
    '**Card:** wire the App to the WebApp.', '',
    '## Card × code', '| Today in the code | For the demand | Status |', '|---|---|---|', '| Uses `Accounts[0]` | An alias | must change |', '',
    '## Estimate', '| Block | With AiDW (h) |', '|---|---|', '| Back | 8–12 |', '| **Total dev** | **11–16 h · ~2–3 days** |', '',
    '- **Risks:** legacy without tests.', '| # | Item | SP |', '|---|---|---|', '| 1 | Spike | 3 |', 'Total **≈ 29 SP**.', '',
    '## Open questions', '', '**Scope**', '- **D1. Does the limit survive', '  a reload?** Today it resets. *For:* Tech Lead *Changes the estimate:* +3 SP',
    '**Answered on 03/11**', '- **D2.** The limit is 10. *For:* PO', '## Sources')
  const e = parseEstimate(survey)
  expect([e.sp, e.hours, e.complexity, e.confidence, e.spSplit, e.devDays, e.risks]).toEqual(
    ['8', '11–16 h', 'High', 'low', '≈ 29 SP', '11–16 h · ~2–3 days', 'legacy without tests.'])
  expect(parseCardAsk(survey)).toBe('wire the App to the WebApp.')
  expect(parseCardPoints(survey)).toEqual([{ today: 'Uses `Accounts[0]`', effect: 'An alias', situation: 'must change' }])
  expect(parseEffort(survey)).toEqual([{ name: 'Back', min: 8, max: 12, label: '8–12' }])
  expect(parseSplit(survey).map(i => [i.n, i.sp])).toEqual([['1', '3']])
  expect(parseDoubts(survey).map(x => [x.id, x.group, x.question, x.why, x.to, x.affects])).toEqual([
    ['D1', 'Scope', 'Does the limit survive a reload?', 'Today it resets.', 'Tech Lead', '+3 SP'],
    ['D2', 'Answered on 03/11', 'The limit is 10.', '', 'PO', ''],
  ])
  expect(parsePoints('P01 — accept the id — origin: description\nP02 — e-mail — origin: criterion 2').map(p => p.text))
    .toEqual(['accept the id', 'e-mail'])
})

test('verification.json format', async () => {
  const v = parseVerification(JSON.stringify({
    at: '2026-12-30T10:00:00', ok: false, worktrees: [
      { repo: 'C:/p/Front', path: 'C:/wt/us-1/Front', tree: 'a', result: 'failed', reason: 'test: exit code 1',
        commands: [{ kind: 'test', command: 'npm test', exit_code: 1, duration_s: 12.5, log: 'x' }] },
      { repo: 'C:/p/Api', path: 'C:\\wt\\us-1\\Api', tree: 'b', result: 'unverified', reason: 'no command', commands: [] },
    ],
  }))
  expect([v?.at, v?.ok]).toEqual(['2026-12-30T10:00:00', false])
  expect(v?.worktrees).toEqual([
    { name: 'Front', result: 'failed', reason: 'test: exit code 1', commands: [{ kind: 'test', command: 'npm test', exitCode: 1, seconds: 12.5 }] },
    { name: 'Api', result: 'unverified', reason: 'no command', commands: [] },
  ])
  expect([parseVerification(''), parseVerification('{}')]).toEqual([null, null])
})

test('metrics files: delegations and orchestrator', async () => {
  const rows = parseDelegations(lines(
    '| Date | Agent | Model | Effort | Label | State | Turns or tools | Duration | Input tokens (with cache) | Output tokens | Cost (USD) | Plan limits | Level | Signals |',
    '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|',
    '| 2026-12-17 | coder | opus | medium | E1 | implementation_complete | 5 | 40s | 50,000 | 200 | 0.4200 | — | complex | migration |',
    '| 2026-12-17 | reviewer | sonnet | high | r1 | ok | 1 | 9s | 1,000 | — | — | — | — | — |'))
  expect(rows.map(r => [r.agent, r.model, r.effort, r.label, r.tools, r.seconds, r.tokens, r.cost])).toEqual([
    ['coder', 'opus', 'medium', 'E1', 5, 40, 50_200, 0.42], ['reviewer', 'sonnet', 'high', 'r1', 1, 9, 1_000, null]])

  const o = parseOrchestrator(lines(
    '| 79aafeb8 | 2026-11-04 08:43 | 2026-11-04 09:10 | claude-opus-5-5 | 3 | 9s | 30 | 3,000 | 600,000 | 1,500 | 0.17 |',
    '## Per step', '| PLAN | 2 | 6s | 20 | 2,000 | 400,000 | 1,000 | 0.1160 |'))
  expect([o.turns, o.tokens, o.cost]).toEqual([3, 604_530, 0.17])
  expect(o.steps).toEqual([{ step: 'PLAN', turns: 2, tokens: 403_020, cost: 0.116 }])

})
