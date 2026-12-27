// Pure reading of the AiDW artifacts: the prompt of a delegation, the agent's final JSON, the metrics file,
// the review rounds and routing.toml. No `$`, so the tests run without the engine.

import type { Delegation as MetricsRow, GoQuota, GoUsage, HoverProvider, OrchestratorRow, OrchestratorStep, OrchestratorUsage, ProviderFamily, ProviderFunction, ProviderInfo, ProviderState, ProviderUsage, ProviderVersion, ProviderWindows, RunningAgent, WorkerFailure } from '../types'
import { t } from './i18n'
import { TERM, fam } from './names'

export type Delegation = { demand: string; task: string | null }

// `Demand folder:`, `Task:` (`Pasta da demanda:`, `Tarefa:` in a pt-BR prompt)
const DEMAND = new RegExp(`${TERM.demandFolder}:\\s*\`?([A-Za-z]:[\\\\/][^\`\\s]*?|\\/[^\`\\s]*?)\`?\\.?(?=\\s|$)`)
const TASK = new RegExp(`${TERM.taskLabel}:\\s*\`?([^\`\\s]+?\\.md)`)

/** An AiDW delegation: the prompt carries the demand folder (without it, it is not AiDW's). */
export function parseDelegation(prompt: string): Delegation | null {
  const demand = DEMAND.exec(prompt)?.[1]
  if (!demand) return null
  return {
    demand: demand.replace(/\\/g, '/').replace(/\/+$/, ''),
    task: TASK.exec(prompt)?.[1] ?? null,
  }
}

/** The last `"state": "<key>"` of the agent's final text. */
export function parseState(text: string): string | null {
  const all = [...text.matchAll(/"state"\s*:\s*"([a-z_]+)"/g)]
  return all.at(-1)?.[1] ?? null
}

/** Label of the metrics line: the task name without `task-`/`tarefa-` and without the agent; with no task, the description. */
export function labelFor(task: string | null, agent: string, description: string): string {
  const base = (agent.split(':').pop() ?? agent).split('-')[0] ?? agent
  if (task) {
    const stem = (task.replace(/\\/g, '/').split('/').pop() ?? '').replace(/\.md$/, '')
    const label = stem.replace(new RegExp(`^${fam('task')}-`), '').replace(/^aidw-/, '').replace(new RegExp(`^${base}-`), '')
    if (label) return label
  }
  return slug(description) || base
}

export function slug(text: string): string {
  return text
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
    .slice(0, 40)
}

/**
 * Delegations and summed tokens of the metrics file (`| Date | Agent | Model | Effort | Label | State | Turns |
 * Duration | Input | Output | Cost | Limits |`; an old file with a Level column is rewritten by `aidw.py migrate`).
 */
export function parseMetrics(text: string): { rows: number; tokens: number } {
  let rows = 0
  let tokens = 0
  for (const line of text.split(/\r?\n/)) {
    const cells = line.split('|').map(c => c.trim())
    if (cells.length < 11 || !/^\d{4}-\d{2}-\d{2}$/.test(cells[1] ?? '')) continue
    rows += 1
    const n = Number((cells[9] ?? '').replace(/[.,\s]/g, ''))
    if (Number.isFinite(n)) tokens += n
    const out = Number((cells[10] ?? '').replace(/[.,\s]/g, ''))
    if (Number.isFinite(out)) tokens += out
  }
  return { rows, tokens }
}

/** "$0.42", "0,42", "1,234.50" → number; "—" or empty → null. */
export function usd(cell: string | undefined): number | null {
  let s = (cell ?? '').replace(/[^\d.,]/g, '')
  if (!/\d/.test(s)) return null
  s = s.includes('.') ? s.replace(/,/g, '') : s.replace(',', '.')
  const n = Number(s)
  return Number.isFinite(n) ? n : null
}

/** The lines of the metrics file, oldest first. */
export function parseDelegations(text: string): MetricsRow[] {
  const num = (s: string | undefined) => {
    const n = Number((s ?? '').replace(/[.,\s]/g, ''))
    return Number.isFinite(n) ? n : 0
  }
  const out: MetricsRow[] = []
  for (const line of text.split(/\r?\n/)) {
    const c = line.split('|').map(x => x.trim())
    if (c.length < 11 || !/^\d{4}-\d{2}-\d{2}$/.test(c[1] ?? '')) continue
    out.push({
      date: c[1] ?? '',
      agent: c[2] ?? '',
      model: c[3] ?? '',
      effort: c[4] ?? '',
      label: c[5] ?? '',
      state: c[6] ?? '',
      tools: num(c[7]),
      seconds: num((c[8] ?? '').replace(/s$/, '')),
      tokens: num(c[9]) + num(c[10]),
      cost: usd(c[11]),
      ...(c[13] && c[13] !== '—' ? { level: c[13] } : {}),
      ...(c[14] && c[14] !== '—' ? { signals: c[14] } : {}),
    })
  }
  return out
}

/**
 * Idle compaction: IDLE_MS after the end of an orchestrator turn with no new message, with the context at
 * IDLE_MIN tokens or more, it compacts by itself — before the 1h cache expires, so coming back does not rewrite the whole
 * conversation (decision, 2026-10-30: the old rule, by step and wait, never fired).
 */
export const IDLE_MS = 50 * 60_000
export const IDLE_MIN = 100_000

/** The lines of the orchestrator metrics file (`aidw.py record --orchestrator`): the main chat per session and model. */
export function parseOrchestrator(text: string): OrchestratorUsage {
  const num = (s: string | undefined) => {
    const n = Number((s ?? '').replace(/[.,\s]|s$/g, ''))
    return Number.isFinite(n) ? n : 0
  }
  const rows: OrchestratorRow[] = []
  const steps: OrchestratorStep[] = []
  for (const line of text.split(/\r?\n/)) {
    const c = line.split('|').map(x => x.trim())
    // | Step | Turns | Duration | Input | Cache written | Cache read | Output | Cost | (or the old Portuguese header)
    if (c.length === 10 && /^[A-Z][A-Z_]*$/.test(c[1] ?? '')) {
      steps.push({
        step: c[1] ?? '',
        turns: num(c[2]),
        tokens: num(c[4]) + num(c[5]) + num(c[6]) + num(c[7]),
        cost: usd(c[8]),
      })
      continue
    }
    if (c.length < 13 || !/^[0-9a-f-]{4,}$/.test(c[1] ?? '')) continue
    const [input, cacheWrite, cacheRead, output] = [num(c[7]), num(c[8]), num(c[9]), num(c[10])]
    rows.push({
      session: c[1] ?? '',
      updated: c[3] ?? '',
      model: c[4] ?? '',
      turns: num(c[5]),
      seconds: num(c[6]),
      tokens: input + cacheWrite + cacheRead + output,
      cacheWrite,
      cacheRead,
      output,
      cost: usd(c[11]),
    })
  }
  return {
    rows,
    steps,
    turns: rows.reduce((n, r) => n + r.turns, 0),
    tokens: rows.reduce((n, r) => n + r.tokens, 0),
    cost: rows.some(r => r.cost !== null) ? rows.reduce((n, r) => n + (r.cost ?? 0), 0) : null,
  }
}

/** Token budget of the demand (sum of the delegations) per level: going over it warns, it does not block. */
export const BUDGET: Record<string, number> = {
  trivial: 300_000,
  simples: 800_000,
  padrao: 2_000_000,
  complexa: 4_000_000,
  critica: 6_000_000,
}

export function budgetFor(level: string | null): number {
  return BUDGET[level ?? 'padrao'] ?? BUDGET.padrao ?? 2_000_000
}

const PLAN_STEPS = new Set(['PLAN', 'TEST_PLAN', 'PLAN_FIX', 'EXPLORE'])

/**
 * The round that matters at the step: the plan review's or the code review's. With a loop (`demand set --loop
 * bug-1234`, the short path after delivery), only its reviews count: `review-<id>-<loop>-r<N>.md`.
 */
export function roundFor(step: string, files: string[], loop?: string | null): { round: number; kind: 'plan' | 'review' | null } {
  const max = (re: RegExp) =>
    files.reduce((m, f) => Math.max(m, Number(re.exec(f)?.[1] ?? 0)), 0)
  if (PLAN_STEPS.has(step)) {
    const round = max(new RegExp(`^${fam('planReview')}-.*-r(\\d+)\\.md$`))
    return { round, kind: round ? 'plan' : null }
  }
  const tag = loop ? loop.replace(/[^a-z0-9-]/gi, '') : ''
  const round = max(tag ? new RegExp(`^review-.*-${tag}-r(\\d+)\\.md$`) : /^review-.*-r(\d+)\.md$/)
  return { round, kind: round ? 'review' : null }
}

/** `aidw.py demand set <id>` in a shell command: the demand id. */
export function demandSetId(command: string): string | null {
  return /aidw\.py["']?\s+demand\s+set\s+["']?([A-Za-z0-9._-]+)/.exec(command)?.[1] ?? null
}

/** The agent's model and effort, as the strip shows them (`Sonnet high`). */
export function agentModel(a: RunningAgent): string {
  return [a.model, a.effort].filter(Boolean).join(' ')
}

/** The agent's tokens, as the strip shows them (`42k`; before the first answer, `starting`). */
export function agentTokens(a: RunningAgent): string {
  return a.tokens ? compact(a.tokens) : t('band.starting')
}

/** The live files of the CLI workers (`aidw.py delegate`), and their temp files. */
export const LIVE_FILE = /^worker-live-\d+\.json$/
export const LIVE_ANY = /^worker-live-/
/** `aidw.py delegate` beats every 5 s; a file that stopped is from a killed run. */
const LIVE_STALE_MS = 30_000
const ACTION_MAX = 48

/** `opencode`, `codex` or `antigravity` (accepting `gemini`); absent or empty is `opencode`. */
export function providerName(raw: unknown): string {
  const p = String(raw ?? '').trim().toLowerCase()
  if (!p) return 'opencode'
  return p === 'gemini' ? 'antigravity' : p
}

/** `opencode-go/deepseek-v4.1-flash` → `DeepSeek v4.1 Flash`; `gpt-6.2-sol` → `GPT-6.2 Sol`; `gemini-4-neon-medium` → `Gemini 4 Neon`; any other id, as it is. */
export function workerModel(id: string): string {
  const m = /deepseek-(v[\d.]+)-(\w+)/i.exec(id)
  if (m) return `DeepSeek ${m[1]} ${cap(m[2]!)}`
  const g = /(?:^|\/)gpt-([\d.]+)-([a-z]+)/i.exec(id)
  if (g) return `GPT-${g[1]} ${cap(g[2]!)}`
  const gem = /(?:^|\/)gemini-([\d.]+)-([a-z]+)(?:-(?:low|medium|high|xhigh|max))?/i.exec(id)
  if (gem) return `Gemini ${gem[1]} ${cap(gem[2]!)}`
  return id
}

const VERBS = { edit: 'worker.edit', read: 'worker.read', search: 'worker.search', shell: 'worker.shell', web: 'worker.web' } as const

/** A CLI worker's card from its live file; null when it is not valid or the run is dead. `clean` hides secrets. */
export function parseLive(name: string, text: string, now: number, clean: (s: string) => string): RunningAgent | null {
  let d: Record<string, unknown>
  try {
    d = JSON.parse(text) as Record<string, unknown>
  } catch {
    return null
  }
  if (!d || typeof d.started_ms !== 'number' || now - Number(d.beat_ms ?? 0) > LIVE_STALE_MS) return null
  const a = d.action as { kind?: string; target?: string } | null
  let action = ''
  if (a?.target) {
    const verb = VERBS[a.kind as keyof typeof VERBS]
    const full = clean(a.target)
    const target = full.length > ACTION_MAX ? `${full.slice(0, ACTION_MAX - 1)}…` : full
    action = verb ? t(verb, { target }) : target
  }
  return {
    key: name,
    agent: String(d.agent ?? ''),
    display: String(d.display ?? d.agent ?? ''),
    label: String(d.label ?? ''),
    since: d.started_ms,
    provider: providerName(d.provider),
    model: workerModel(String(d.model_id ?? '')),
    effort: String(d.effort ?? ''),
    ...(Number(d.tokens) > 0 ? { tokens: Number(d.tokens) } : {}),
    ...(action ? { action } : {}),
  }
}

/** The provider functions of a `providers` answer; invalid entries are ignored and absent is empty. */
function parseProviderFunctions(raw: unknown): ProviderFunction[] {
  if (!Array.isArray(raw)) return []
  const out: ProviderFunction[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const r = item as Record<string, unknown>
    const name = typeof r.name === 'string' ? r.name.trim() : ''
    const provider = typeof r.provider === 'string' ? r.provider.trim() : ''
    if (!name || !provider || !Array.isArray(r.options)) continue
    const options = r.options.filter((x): x is string => typeof x === 'string' && x.trim() !== '')
    if (!options.length) continue
    const model = typeof r.model === 'string' ? (r.model.trim() || 'auto') : undefined
    out.push({ name, provider, options, ...(model !== undefined ? { model } : {}) })
  }
  return out
}

/** The model families of a provider; undefined when the answer is from an older AiDW. */
function parseProviderFamilies(raw: unknown): ProviderFamily[] | undefined {
  if (raw === undefined) return undefined
  if (!Array.isArray(raw)) return []
  const out: ProviderFamily[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const r = item as Record<string, unknown>
    const family = typeof r.family === 'string' ? r.family.trim() : ''
    if (!family) continue
    const label = typeof r.label === 'string' ? r.label.trim() : ''
    const model_id = typeof r.model_id === 'string' ? r.model_id.trim() : ''
    out.push({ family, label: label || family, model_id })
  }
  return out
}

/** The version of a provider; null without cache, undefined when the answer is from an older AiDW. */
function parseProviderVersion(raw: unknown): ProviderVersion | null | undefined {
  if (raw === undefined) return undefined
  if (!raw || typeof raw !== 'object') return null
  const r = raw as Record<string, unknown>
  return {
    installed: String(r.installed ?? ''),
    latest: String(r.latest ?? ''),
    state: String(r.state ?? ''),
    message: String(r.message ?? ''),
    at: String(r.at ?? ''),
  }
}

/** The models that appeared since the last check; undefined when the answer is from an older AiDW. */
function parseNewModels(raw: unknown): string[] | undefined {
  if (raw === undefined) return undefined
  if (!Array.isArray(raw)) return []
  return raw.filter((x): x is string => typeof x === 'string' && x.trim() !== '').map(x => x.trim())
}

/** The last JSON line of an `aidw.py providers` answer (list, action or usage); null when it is not valid. */
export function parseProviders(stdout: string): { providers: ProviderInfo[]; functions: ProviderFunction[]; error: string } | null {
  const line = stdout.split(/\r?\n/).reverse().find(l => l.trimStart().startsWith('{'))
  try {
    const d = JSON.parse(line ?? '') as { providers?: unknown; functions?: unknown; error?: unknown }
    if (!d || typeof d !== 'object' || !Array.isArray(d.providers)) return null
    const providers: ProviderInfo[] = []
    for (const raw of d.providers) {
      if (!raw || typeof raw !== 'object') continue
      const r = raw as Record<string, unknown>
      const name = String(r.name ?? '')
      if (!name) continue
      const usage = r.usage && typeof r.usage === 'object' ? parseProviderUsage(r.usage as Record<string, unknown>) : null
      const state = String(r.state ?? 'off')
      const families = parseProviderFamilies(r.families)
      const version = parseProviderVersion(r.version)
      const newModels = parseNewModels(r.new_models)
      providers.push({
        name,
        label: String(r.label ?? name),
        active: r.active === true,
        state: (state === 'on' || state === 'off' || state === 'not_installed' || state === 'blocked' ? state : 'off') as ProviderState,
        reason: String(r.reason ?? ''),
        ...(usage ? { usage } : {}),
        ...(families !== undefined ? { families } : {}),
        ...(version !== undefined ? { version } : {}),
        ...(newModels !== undefined ? { new_models: newModels } : {}),
      })
    }
    return { providers, functions: parseProviderFunctions(d.functions), error: String(d.error ?? '') }
  } catch {
    return null
  }
}

function parseProviderUsage(raw: Record<string, unknown>): ProviderUsage {
  const out: ProviderUsage = {}
  if (typeof raw.plan === 'string' && raw.plan) out.plan = raw.plan
  if (typeof raw.error === 'string' && raw.error) out.error = raw.error
  const windows: ProviderWindows = {}
  const list = raw.windows && typeof raw.windows === 'object' ? (raw.windows as Record<string, unknown>) : {}
  for (const key of ['5h', '7d', '30d'] as const) {
    const item = list[key]
    if (!item || typeof item !== 'object') continue
    const w = item as Record<string, unknown>
    const percent = Number(w.percent)
    if (!Number.isFinite(percent)) continue
    windows[key] = { percent, resetsAt: String(w.resetsAt ?? w.resets_at ?? '') }
  }
  if (Object.keys(windows).length) out.windows = windows
  const tokens = raw.tokens && typeof raw.tokens === 'object' ? (raw.tokens as Record<string, unknown>) : null
  const use = (value: unknown) => {
    if (!value || typeof value !== 'object') return null
    const v = value as Record<string, unknown>
    const t = Number(v.tokens)
    const c = Number(v.calls)
    return Number.isFinite(t) && Number.isFinite(c) ? { tokens: t, calls: c } : null
  }
  const today = use(tokens?.today)
  const week = use(tokens?.week)
  if (today && week) out.tokens = { today, week }
  return out
}

/** OpenCode's tokens and quota from its usage entry; the quota only when the three windows are there. */
function goUsageOf(u: ProviderUsage | undefined): GoUsage | undefined {
  const tokens = u?.tokens
  if (!tokens) return undefined
  const windows = u?.windows ?? {}
  const whole = (['5h', '7d', '30d'] as const).every(k => windows[k] && Number.isFinite(windows[k]!.percent))
  const quota: GoQuota | undefined = whole
    ? {
        '5h': { percent: windows['5h']!.percent, resetsAt: windows['5h']!.resetsAt },
        '7d': { percent: windows['7d']!.percent, resetsAt: windows['7d']!.resetsAt },
        '30d': { percent: windows['30d']!.percent, resetsAt: windows['30d']!.resetsAt },
      }
    : undefined
  return { today: tokens.today, week: tokens.week, ...(quota ? { quota } : {}) }
}

const HOVER_ORDER = ['opencode', 'codex', 'antigravity'] as const

/** The hover blocks: every active CLI provider, in the order OpenCode, Codex, Antigravity. */
export function hoverUsageFrom(providers: ProviderInfo[] | null, usage: Record<string, ProviderUsage> | null): HoverProvider[] {
  const out: HoverProvider[] = []
  // Before the list is read, keep the old OpenCode measurement when it is there.
  if (providers === null) {
    const u = usage?.opencode
    const go = goUsageOf(u)
    if (!go) return out
    const windows = u?.windows
    return [{
      name: 'opencode',
      label: 'OpenCode',
      go,
      ...(windows ? { windows } : {}),
      ...(u?.error ? { error: u.error } : {}),
      hasUsage: true,
    }]
  }
  for (const name of HOVER_ORDER) {
    const p = providers.find(x => x.name === name)
    if (!p || !p.active || p.state !== 'on') continue
    const u = usage?.[name]
    const item: HoverProvider = { name, label: p.label || name, hasUsage: !!u }
    if (u?.error) item.error = u.error
    if (u?.windows && Object.keys(u.windows).length) item.windows = u.windows
    if (name === 'opencode') {
      const go = goUsageOf(u)
      if (go) item.go = go
    }
    out.push(item)
  }
  return out
}

/** The CLI workers that failed, by agent and delivery, latest first (`worker-runs.jsonl`). */
export function parseWorkerFailures(text: string): WorkerFailure[] {
  const groups = new Map<string, WorkerFailure & { failed: boolean }>()
  for (const line of text.split(/\r?\n/)) {
    let r: Record<string, unknown> | null
    try {
      r = JSON.parse(line) as Record<string, unknown> | null
    } catch {
      continue
    }
    if (!r || typeof r !== 'object') continue
    const agent = String(r.agent ?? r.role ?? '')
    const delivery = String(r.delivery ?? '')
    const provider = providerName(r.provider)
    const key = `${provider}|${agent}|${delivery}`
    const old = groups.get(key)
    groups.delete(key)
    groups.set(key, {
      agent,
      delivery,
      model: workerModel(String(r.model_id ?? '')),
      provider,
      failures: Number(r.failures ?? (r.ok ? 0 : 1)),
      limit: Number(r.limit ?? 2),
      runs: (old?.runs ?? 0) + 1,
      error: r.ok ? (old?.error ?? '') : String(r.error || r.state || ''),
      failed: (old?.failed ?? false) || !r.ok,
    })
  }
  return [...groups.values()].filter(g => g.failed).reverse().map(({ failed: _, ...g }) => g)
}

/** How many agents fit in the strip, one line each; when they do not all fit, the last line sums up the rest. */
export function agentsShown(count: number, rows: number): number {
  const budget = Math.max(2, rows)
  return count <= budget ? count : budget - 1
}

/** 1234567 → "1.2M"; 117050 → "117k". */
export function compact(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${Math.round(n / 1_000)}k`
  return String(n)
}

const MODELS = new Set(['haiku', 'sonnet', 'opus', 'fable'])
const EFFORTS = new Set(['low', 'medium', 'high', 'xhigh', 'max'])
const cap = (x: string) => (x ? x[0]!.toUpperCase() + x.slice(1) : x)

/** The runtime.json agent, in what the strip shows. */
export type AgentDef = { name: string; display?: string; model?: string; effort?: string }

/**
 * The name, model and effort of a variant (`busca`, `busca-sonnet-medium`, `dev-medium`): what the name does not say
 * comes from the base agent in runtime.json; a model swapped without effort in the name has no effort.
 */
export function agentSpec(
  variant: string,
  agents: AgentDef[],
  override?: { model?: string; effort?: string },
): { display: string; model: string; effort: string } {
  const v = variant.split(':').pop() ?? variant
  const base = agents
    .filter(a => v === a.name || v.startsWith(`${a.name}-`))
    .sort((a, b) => b.name.length - a.name.length)[0]
  if (!base) return { display: v, model: cap(override?.model ?? ''), effort: override?.effort ?? '' }
  let model = base.model ?? ''
  let effort = base.effort ?? ''
  const rest = v.slice(base.name.length).split('-').filter(Boolean)
  const m = rest.find(x => MODELS.has(x))
  if (m) {
    model = m
    effort = ''
  }
  effort = rest.find(x => EFFORTS.has(x)) ?? effort
  if (override?.model) model = override.model
  if (override?.effort) effort = override.effort
  return { display: base.display || cap(base.name), model: cap(model), effort }
}
