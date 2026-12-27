import { describe, expect, test } from 'claude-code/testing'

import {
  agentSpec,
  agentsShown,
  compact,
  demandSetId,
  hoverUsageFrom,
  labelFor,
  parseDelegation,
  parseDelegations,
  parseLive,
  parseMetrics,
  parseOrchestrator,
  parseProviders,
  parseState,
  parseWorkerFailures,
  providerName,
  roundFor,
  workerModel,
} from '../hooks/aidw'
import { setLang } from '../hooks/i18n'

// These tests keep the old Portuguese UI strings and artifacts (compatibility); the English ones are in i18n.test.ts.
setLang('pt-BR')

const providerRow = (name: string, label: string, over: Record<string, unknown> = {}) =>
  ({ name, label, active: false, state: 'off', reason: '', ...over })
const providersJson = (providers: unknown[], error = '') => JSON.stringify({ providers, error })

describe('métricas do orquestrador', () => {
  test('soma as sessões do orchestrator-metrics.md', async () => {
    const md = [
      '# Métricas do orquestrador', '',
      '| Sessão | Início | Atualizado | Modelo | Turnos | Duração | Entrada | Cache escrito | Cache lido | Saída | Custo equiv. (USD) |',
      '|---|---|---|---|---|---|---|---|---|---|---|',
      '| 79aafeb8 | 2026-10-21 08:43 | 2026-10-21 09:10 | claude-opus-5-5 | 2 | 50s | 15 | 302,000 | 300,000 | 1,500 | 2.51 |',
      '| dcc0d767 | 2026-10-21 10:00 | 2026-10-21 10:05 | claude-opus-5-5 | 1 | 9s | 5 | 1,000 | 1,000 | 100 | — |',
    ].join('\n')
    const o = parseOrchestrator(md)
    expect(o.rows.map(r => [r.session, r.turns, r.seconds, r.tokens, r.cacheRead, r.cost])).toEqual([
      ['79aafeb8', 2, 50, 603_515, 300_000, 2.51],
      ['dcc0d767', 1, 9, 2_105, 1_000, null],
    ])
    expect([o.turns, o.tokens, o.cost]).toEqual([3, 605_620, 2.51])
    expect(parseOrchestrator('')).toEqual({ rows: [], steps: [], turns: 0, tokens: 0, cost: null })
  })

  test('seção Por etapa: os turnos do chat principal por etapa da demanda', async () => {
    const md = [
      '| Sessão | Início | Atualizado | Modelo | Turnos | Duração | Entrada | Cache escrito | Cache lido | Saída | Custo equiv. (USD) |',
      '|---|---|---|---|---|---|---|---|---|---|---|',
      '| 79aafeb8 | 2026-11-04 08:43 | 2026-11-04 09:10 | claude-opus-5-5 | 3 | 9s | 30 | 3,000 | 600,000 | 1,500 | 0.17 |',
      '', '## Por etapa', '',
      '| Etapa | Turnos | Duração | Entrada | Cache escrito | Cache lido | Saída | Custo equiv. (USD) |',
      '|---|---|---|---|---|---|---|---|',
      '| PLAN | 2 | 6s | 20 | 2,000 | 400,000 | 1,000 | 0.1160 |',
      '| PLAN_APPROVAL | 1 | 3s | 10 | 1,000 | 200,000 | 500 | — |',
    ].join('\n')
    const o = parseOrchestrator(md)
    expect(o.rows.length).toBe(1)
    expect(o.steps).toEqual([
      { step: 'PLAN', turns: 2, tokens: 403_020, cost: 0.116 },
      { step: 'PLAN_APPROVAL', turns: 1, tokens: 201_510, cost: null },
    ])
  })
})

describe('delegação do AiDW', () => {
  test('lê pasta da demanda e tarefa do prompt', async () => {
    const d = parseDelegation(
      'Tarefa: C:/AiDW/contexts/exemplo/demandas/us-1/task-codificador-rota.md. ' +
        'Pasta da demanda: C:/AiDW/contexts/exemplo/demandas/us-1. No MCP tools needed.',
    )
    expect(d).toEqual({
      demand: 'C:/AiDW/contexts/exemplo/demandas/us-1',
      task: 'C:/AiDW/contexts/exemplo/demandas/us-1/task-codificador-rota.md',
    })
  })

  test('aceita barra invertida e crase', async () => {
    const d = parseDelegation('Pasta da demanda: `C:\\AiDW\\demandas\\bug-2`')
    expect(d?.demand).toBe('C:/AiDW/demandas/bug-2')
  })

  test('sem pasta da demanda não é delegação do AiDW', async () => {
    expect(parseDelegation('Find the config loader')).toBe(null)
  })
})

describe('resultado do agente', () => {
  test('o state é o último do texto', async () => {
    expect(parseState('{"state": "implementation_complete"} ... {"state": "review_changes_requested"}')).toBe(
      'review_changes_requested',
    )
    expect(parseState('sem json')).toBe(null)
  })

  test('rótulo vem da tarefa, sem tarefa- e sem o agente', async () => {
    expect(labelFor('C:/d/task-codificador-rota-fast.md', 'aidw:codificador-high', 'x')).toBe('rota-fast')
    expect(labelFor('task-aidw-revisor-pr9586.md', 'revisor', 'x')).toBe('pr9586')
    expect(labelFor(null, 'explorador', 'Explorar fluxo de cadastro')).toBe('explorar-fluxo-de-cadastro')
  })
})

describe('estado da demanda', () => {
  test('soma as linhas do metrics.md (cabeçalho em português, sem a coluna Nível depois do migrate)', async () => {
    const md = [
      '| Data | Agente | Modelo | Effort | Label | State | Turnos | Duração | Tokens entrada | Tokens saída | Custo | Limites |',
      '|---|---|---|---|---|---|---|---|---|---|---|---|',
      '| 2026-09-28 | revisor | sonnet | high | plano-r1 | ok | — | 0s | — | — | — | — |',
      '| 2026-09-28 | revisor | sonnet | medium | plano-r2 | ok | 17 | 278s | 103,974 | — | — | — |',
      '| 2026-09-29 | codificador | gpt | high | t1 | ok | 3 | 10s | 1,000 | 500 | 0.1 | — |',
    ].join('\n')
    expect(parseMetrics(md)).toEqual({ rows: 3, tokens: 105_474 })
  })

  test('reads the new metrics.md, without the Level column', async () => {
    const md = [
      '| Date | Agent | Model | Effort | Label | State | Turns or tools | Duration | Input tokens (with cache) | Output tokens | Cost (USD) | Plan limits |',
      '|---|---|---|---|---|---|---|---|---|---|---|---|',
      '| 2026-11-05 | reviewer | sonnet | high | plan-r1 | review_findings | 17 | 278s | 103,974 | — | 0.4200 | — |',
      '| 2026-11-05 | coder | sonnet | medium | e1-r1 | implementation_complete | 3 | 10s | 1,000 | 500 | — | — |',
    ].join('\n')
    expect(parseMetrics(md)).toEqual({ rows: 2, tokens: 105_474 })
    const rows = parseDelegations(md)
    expect(rows.map(r => [r.agent, r.model, r.effort, r.label, r.tools, r.seconds, r.cost])).toEqual([
      ['reviewer', 'sonnet', 'high', 'plan-r1', 17, 278, 0.42],
      ['coder', 'sonnet', 'medium', 'e1-r1', 3, 10, null],
    ])
  })

  test('reads the v4 metrics.md with trailing Level and Signals columns', async () => {
    const md = [
      '| Date | Agent | Model | Effort | Label | State | Turns or tools | Duration | Input tokens (with cache) | Output tokens | Cost (USD) | Plan limits | Level | Signals |',
      '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|',
      '| 2026-12-17 | coder | opus | medium | E1 | implementation_complete | 5 | 40s | 50,000 | — | 0.4200 | — | complex | migration, files=4 |',
    ].join('\n')
    expect(parseMetrics(md)).toEqual({ rows: 1, tokens: 50_000 })
    const row = parseDelegations(md)[0]
    expect([row?.agent, row?.model, row?.effort, row?.cost, row?.level, row?.signals]).toEqual([
      'coder', 'opus', 'medium', 0.42, 'complex', 'migration, files=4',
    ])
  })

  test('rodada da revisão do código e do plano', async () => {
    const files = ['review-900190-r1.md', 'review-900190-r4.md', 'plan-review-900190-r2.md', 'plan-900190.md']
    expect(roundFor('CODER_FIX', files)).toEqual({ round: 4, kind: 'review' })
    expect(roundFor('PLAN_FIX', files)).toEqual({ round: 2, kind: 'plan' })
    expect(roundFor('IMPLEMENT', ['plan.md'])).toEqual({ round: 0, kind: null })
  })

  test('com um laço depois da entrega, só as revisões dele contam', async () => {
    const files = ['review-9001-r4.md', 'review-9001-bug-1234-r1.md', 'review-9001-bug-1235-r2.md']
    expect(roundFor('CODER_FIX', files, 'bug-1234')).toEqual({ round: 1, kind: 'review' })
    expect(roundFor('CODER_FIX', files, 'bug-1')).toEqual({ round: 0, kind: null })
    expect(roundFor('CODER_FIX', files)).toEqual({ round: 4, kind: 'review' })
  })

  test('demand set no shell', async () => {
    expect(demandSetId('python "C:/AiDW/aidw.py" demand set us-900190 --step REVIEW')).toBe('us-900190')
    expect(demandSetId('python aidw.py demand show us-1')).toBe(null)
  })

  test('tokens compactos', async () => {
    expect(compact(1_234_567)).toBe('1.2M')
    expect(compact(117_050)).toBe('117k')
    expect(compact(950)).toBe('950')
  })
})

test('agentes na faixa: uma linha por agente; sem altura para todos, a última linha resume o resto', () => {
  expect(agentsShown(6, 8)).toBe(6)
  expect(agentsShown(6, 4)).toBe(3)
  expect(agentsShown(6, 0)).toBe(1)
})

test('agentSpec: o modelo e o effort vêm da variante e do agente base', () => {
  const agents = [
    { name: 'busca', display: 'Busca', model: 'haiku', effort: '' },
    { name: 'dev', display: 'Dev', model: 'sonnet', effort: 'high' },
  ]
  expect(agentSpec('busca', agents)).toEqual({ display: 'Busca', model: 'Haiku', effort: '' })
  expect(agentSpec('aidw:busca-sonnet-medium', agents)).toEqual({ display: 'Busca', model: 'Sonnet', effort: 'medium' })
  expect(agentSpec('dev-medium', agents)).toEqual({ display: 'Dev', model: 'Sonnet', effort: 'medium' })
  expect(agentSpec('aidw:dev', agents, { model: 'opus', effort: 'medium' })).toEqual({ display: 'Dev', model: 'Opus', effort: 'medium' })
  expect(agentSpec('general-purpose', agents)).toEqual({ display: 'general-purpose', model: '', effort: '' })
})

test('parseLive: esconde segredo antes de cortar; arquivo inválido ou parado não vira card', () => {
  const file = (over: object) => JSON.stringify({ agent: 'qa', started_ms: 1, beat_ms: 1_000, tokens: 0, ...over })
  const clean = (s: string) => s.replace(/SEGREDO\w+/, '***')
  const a = parseLive('worker-live-1.json', file({ action: { kind: 'shell', target: `curl ${'x'.repeat(38)} SEGREDO123456 fim` } }), 2_000, clean)
  expect(a?.action).not.toContain('SEGREDO')
  expect(a?.tokens).toBeUndefined()
  expect(a?.provider).toBe('opencode')
  expect(parseLive('w', '{', 2_000, clean)).toBeNull()
  expect(parseLive('w', 'null', 2_000, clean)).toBeNull()
  expect(parseLive('w', file({}), 40_000, clean)).toBeNull()
  const codex = parseLive('w', file({ provider: 'codex', model_id: 'gpt-6.2-sol', effort: 'high' }), 2_000, clean)
  expect([codex?.provider, codex?.model]).toEqual(['codex', 'GPT-6.2 Sol'])
  const google = parseLive('w', file({ provider: 'gemini', model_id: 'gemini-4-neon-medium', effort: 'medium' }), 2_000, clean)
  expect([google?.provider, google?.model, google?.effort]).toEqual(['antigravity', 'Gemini 4 Neon', 'medium'])
})

test('parseWorkerFailures: só quem falhou, por entrega; quem recuperou fica com 0', () => {
  const run = (o: object) => JSON.stringify({ agent: 'Dev', model_id: 'm', limit: 2, ...o })
  const list = parseWorkerFailures([
    run({ delivery: 'E1', ok: false, error: 'x', failures: 1 }), 'lixo', run({ delivery: 'E2', ok: true, failures: 0 }),
    run({ delivery: 'E1', ok: true, failures: 0 }), run({ delivery: 'E3', ok: false, state: 'implementation_failed', failures: 1 }),
    run({ delivery: 'E4', provider: 'gemini', model_id: 'gemini-4-neon-medium', ok: false, failures: 2 }),
    run({ delivery: 'E5', provider: 'codex', model_id: 'gpt-6.2-sol', ok: false, failures: 1 }),
  ].join('\n'))
  expect(list.map(w => [w.delivery, w.failures, w.runs, w.error, w.provider])).toEqual([
    ['E5', 1, 1, '', 'codex'],
    ['E4', 2, 1, '', 'antigravity'],
    ['E3', 1, 1, 'implementation_failed', 'opencode'],
    ['E1', 0, 2, 'x', 'opencode'],
  ])
  expect(list.map(w => w.model)).toEqual(['GPT-6.2 Sol', 'Gemini 4 Neon', 'm', 'm'])
  const split = parseWorkerFailures([
    run({ agent: 'Dev', delivery: 'E1', provider: 'opencode', model_id: 'opencode-go/deepseek-v4.1-flash', ok: false, failures: 1 }),
    run({ agent: 'Dev', delivery: 'E1', provider: 'codex', model_id: 'gpt-6.2-sol', ok: false, failures: 1 }),
  ].join('\n'))
  expect(split.map(w => [w.provider, w.delivery])).toEqual([['codex', 'E1'], ['opencode', 'E1']])
})

test('workerModel: nomes legíveis de Codex e Google, sem repetir o effort', () => {
  expect(workerModel('opencode-go/deepseek-v4.1-flash')).toBe('DeepSeek v4.1 Flash')
  expect(workerModel('gpt-6.2-sol')).toBe('GPT-6.2 Sol')
  expect(workerModel('gpt-6-luna')).toBe('GPT-6 Luna')
  expect(workerModel('gemini-4-neon-medium')).toBe('Gemini 4 Neon')
  expect(workerModel('gemini-4-carbon-high')).toBe('Gemini 4 Carbon')
  expect(workerModel('gemini-4-neon')).toBe('Gemini 4 Neon')
  expect(workerModel('outro-id')).toBe('outro-id')
  expect(providerName('gemini')).toBe('antigravity')
  expect(providerName(undefined)).toBe('opencode')
})

test('parseProviders: provedores, funções e cotas', () => {
  const functions = [
    { name: 'explore', provider: 'opencode', options: ['claude', 'opencode', 'codex', 'antigravity'] },
    { name: 'second_opinion', provider: 'codex', options: ['none', 'codex', 'antigravity'] },
  ]
  const answer = parseProviders(JSON.stringify({
    providers: [
      providerRow('claude', 'Claude', { active: true, state: 'on' }),
      providerRow('opencode', 'OpenCode', {
        active: true, state: 'on',
        usage: {
          plan: 'plus',
          windows: { '5h': { percent: 12, resetsAt: '2026-12-26T17:30:40Z' }, '7d': { percent: 40 } },
          error: '',
          tokens: { today: { tokens: 100, calls: 2 }, week: { tokens: 900, calls: 9 } },
        },
      }),
    ],
    functions,
    error: '',
  }))
  expect(answer?.providers.map(p => p.name)).toEqual(['claude', 'opencode'])
  expect(answer?.functions).toEqual(functions)
  expect(answer?.providers[1]?.usage?.windows?.['5h']).toEqual({ percent: 12, resetsAt: '2026-12-26T17:30:40Z' })
  expect(answer?.providers[1]?.usage?.windows?.['7d']).toEqual({ percent: 40, resetsAt: '' })
  // absent functions: empty; invalid entries are dropped
  expect(parseProviders(providersJson([providerRow('claude', 'Claude')]))?.functions).toEqual([])
  const bad = parseProviders(JSON.stringify({
    providers: [],
    functions: [
      { name: '', provider: 'codex', options: ['codex'] },
      { name: 'code', provider: 'codex', options: 'x' },
      { name: 'docs', provider: 'codex', options: [1] },
      { name: 'ok', provider: 'codex', options: ['codex', 1] },
    ],
  }))
  expect(bad?.functions).toEqual([{ name: 'ok', provider: 'codex', options: ['codex'] }])
  expect(parseProviders('não é json')).toBeNull()
})

test('parseProviders: famílias, versão, modelos novos e modelo por função; resposta antiga omite os campos', () => {
  const answer = parseProviders(JSON.stringify({
    providers: [
      providerRow('codex', 'Codex', {
        families: [
          { family: 'terra', label: 'Terra', model_id: 'gpt-6.1-terra' },
          { family: 'astra', label: 'Astra', model_id: 'gpt-6.1-astra' },
          { family: '', label: 'ignored', model_id: 'x' },
        ],
        version: { installed: '0.179.0', latest: '0.180.0', state: 'available', message: '', at: '2026-12-26T22:40:00' },
        new_models: ['gpt-6.2-terra', 1, ' gpt-6.2-sol '],
      }),
      providerRow('antigravity', 'Antigravity', { families: [], version: null, new_models: [] }),
    ],
    functions: [
      { name: 'code', provider: 'codex', options: ['codex'], model: 'terra' },
      { name: 'docs', provider: 'codex', options: ['codex'], model: '' },
      { name: 'old', provider: 'codex', options: ['codex'] },
    ],
    error: '',
  }))
  expect(answer?.providers[0]?.families).toEqual([
    { family: 'terra', label: 'Terra', model_id: 'gpt-6.1-terra' },
    { family: 'astra', label: 'Astra', model_id: 'gpt-6.1-astra' },
  ])
  expect(answer?.providers[0]?.version).toEqual({
    installed: '0.179.0', latest: '0.180.0', state: 'available', message: '', at: '2026-12-26T22:40:00',
  })
  expect(answer?.providers[0]?.new_models).toEqual(['gpt-6.2-terra', 'gpt-6.2-sol'])
  expect(answer?.providers[1]?.name).toBe('antigravity')
  expect(answer?.functions).toEqual([
    { name: 'code', provider: 'codex', options: ['codex'], model: 'terra' },
    { name: 'docs', provider: 'codex', options: ['codex'], model: 'auto' },
    { name: 'old', provider: 'codex', options: ['codex'] },
  ])
  expect(answer?.providers[1]?.families).toEqual([])
  expect(answer?.providers[1]?.version).toBeNull()
  expect(answer?.providers[1]?.new_models).toEqual([])
  // old AiDW: no fields; they stay absent so the panel draws as before
  const old = parseProviders(JSON.stringify({
    providers: [providerRow('claude', 'Claude', { active: true, state: 'on' })],
    functions: [{ name: 'code', provider: 'claude', options: ['claude'] }],
  }))
  expect('families' in (old?.providers[0] ?? {})).toBe(false)
  expect('version' in (old?.providers[0] ?? {})).toBe(false)
  expect('new_models' in (old?.providers[0] ?? {})).toBe(false)
  expect('model' in (old?.functions[0] ?? {})).toBe(false)
})

test('hoverUsageFrom: um provedor, três provedores e desligado fora da lista', () => {
  const map = {
    opencode: {
      windows: { '5h': { percent: 12, resetsAt: '' }, '7d': { percent: 40, resetsAt: '' } },
      tokens: { today: { tokens: 100, calls: 2 }, week: { tokens: 900, calls: 9 } },
    },
  }
  // before the list is read, the OpenCode measurement still feeds the hover
  const one = hoverUsageFrom(null, map)
  expect(one.map(h => h.name)).toEqual(['opencode'])
  expect(one[0]?.go).toEqual({ today: { tokens: 100, calls: 2 }, week: { tokens: 900, calls: 9 } })
  expect(one[0]?.go?.quota).toBeUndefined()
  expect(one[0]?.hasUsage).toBe(true)
  const list = parseProviders(JSON.stringify({
    providers: [
      providerRow('claude', 'Claude', { active: true, state: 'on' }),
      providerRow('codex', 'Codex', { active: true, state: 'on' }),
      providerRow('opencode', 'OpenCode', { active: true, state: 'on' }),
      providerRow('antigravity', 'Antigravity', { active: true, state: 'on' }),
    ],
  }))?.providers ?? []
  const usage = {
    opencode: {
      windows: { '5h': { percent: 1, resetsAt: '' }, '7d': { percent: 2, resetsAt: '' }, '30d': { percent: 3, resetsAt: '' } },
      tokens: { today: { tokens: 1, calls: 1 }, week: { tokens: 2, calls: 2 } },
    },
    codex: { windows: { '5h': { percent: 80, resetsAt: '' } } },
    antigravity: { windows: {}, error: 'not signed in' },
  }
  const three = hoverUsageFrom(list, usage)
  expect(three.map(h => h.name)).toEqual(['opencode', 'codex', 'antigravity'])
  expect(three[0]?.go?.quota?.['30d'].percent).toBe(3)
  expect(three[1]?.windows?.['5h']?.percent).toBe(80)
  expect(three[2]?.windows).toBeUndefined()
  expect(three[2]?.error).toBe('not signed in')
  expect(three[2]?.hasUsage).toBe(true)
  // turning Codex off removes it from the hover; no active provider, no hover
  const off = list.map(p => (p.name === 'codex' ? { ...p, active: false, state: 'off' as const } : p))
  expect(hoverUsageFrom(off, usage).map(h => h.name)).toEqual(['opencode', 'antigravity'])
  expect(hoverUsageFrom([], usage)).toEqual([])
})
