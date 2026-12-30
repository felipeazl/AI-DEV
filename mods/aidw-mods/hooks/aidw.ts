// Pure reading of the AiDW artifacts: the prompt of a delegation, the agent's final JSON, the metrics files,
// and the review round. No `$`, so the tests run without the engine.

import type { Delegation as MetricsRow, OrchestratorRow, OrchestratorStep, OrchestratorUsage, RunningAgent } from '../types'
import { t } from './i18n'

export type Delegation = { demand: string; task: string | null }

// `Demand folder: <dir>.` and `Task: <file>.md` in the prompt
const DEMAND = /Demand folder:\s*`?([A-Za-z]:[\\/][^`\s]*?|\/[^`\s]*?)`?\.?(?=\s|$)/
const TASK = /Task:\s*`?([^`\s]+?\.md)/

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

/** Label of the metrics line: the task name without `task-` and without the agent; with no task, the description. */
export function labelFor(task: string | null, agent: string, description: string): string {
  const base = (agent.split(':').pop() ?? agent).split('-')[0] ?? agent
  if (task) {
    const stem = (task.replace(/\\/g, '/').split('/').pop() ?? '').replace(/\.md$/, '')
    const label = stem.replace(/^task-/, '').replace(/^aidw-/, '').replace(new RegExp(`^${base}-`), '')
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
    // | Step | Turns | Duration | Input | Cache written | Cache read | Output | Cost |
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

/**
 * The review round of the demand. With a loop (`demand set --loop bug-1234`, the short path after delivery), only its
 * reviews count: `review-<id>-<loop>-r<N>.md`.
 */
export function roundFor(files: string[], loop?: string | null): number {
  const tag = loop ? loop.replace(/[^a-z0-9-]/gi, '') : ''
  const re = tag ? new RegExp(`^review-.*-${tag}-r(\\d+)\\.md$`) : /^review-.*-r(\d+)\.md$/
  return files.reduce((m, f) => Math.max(m, Number(re.exec(f)?.[1] ?? 0)), 0)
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

const cap = (x: string) => (x ? x[0]!.toUpperCase() + x.slice(1) : x)

/** The runtime.json agent, in what the strip shows. */
export type AgentDef = { name: string; display?: string; model?: string; effort?: string }

/** The name, model and effort of a delegation: the call's and the route's override the agent's in runtime.json. */
export function agentSpec(
  subagentType: string,
  agents: AgentDef[],
  override?: { model?: string; effort?: string },
): { display: string; model: string; effort: string } {
  const name = subagentType.split(':').pop() ?? subagentType
  const base = agents.find(a => a.name === name)
  return {
    display: base ? base.display || cap(base.name) : name,
    model: cap(override?.model || base?.model || ''),
    effort: override?.effort || base?.effort || '',
  }
}
