// Reading the artifacts of an AiDW demand for the panels: the steps, the kind, the timeline, the review findings and
// the triage, the verification, the acceptance criteria and the survey. Pure (no `$`): register.tsx reads the files
// and hands over the text. Real formats vary between demands: the rules are lenient. Headings, labels and columns are
// English (the fixed contract); the values may be written in the context's language.

import type {
  CardPoint,
  DemandKind,
  Doubt,
  EffortBlock,
  Estimate,
  Finding,
  Point,
  PrComment,
  PrTriage,
  Progress,
  ProgressStage,
  SplitItem,
  TimelineItem,
  Verification,
} from '../types'

import { tk } from './i18n'

/** The plan file family (`plan-<id>.md`), without the plan review. */
export const isPlanFile = (f: string) => /^plan-(?!review-).*\.md$/.test(f)

// ---------------------------------------------------------------------------------------------------------------
// Steps, kind and timeline

export type DemandFile = { id?: string; title?: string; step?: string; status?: string; note?: string; summary?: string;
  repos?: { repo?: string; path?: string; branch?: string; base?: string; system?: string | null; pr?: string;
    head?: string; source?: string }[]; history?: { step: string; at: string }[]
  /** Fix loop after delivery (`demand set --loop`); the Tasks of each ticket (`--task`). */
  loop?: string; tasks?: Record<string, string>
  /** Steps outside the context the demand goes through (`demand set --extra-step`). */
  extra_steps?: string[] }

/** The v5 steps a demand.json on disk may still hold, as their v6 equivalent (`HUMAN_APPROVAL` depends on history). */
const V5_STEPS: Record<string, string> = {
  EXPLORE: 'UNDERSTAND', PLAN_FIX: 'PLAN', TEST_PLAN: 'IMPLEMENT', TEST_ADJUST: 'IMPLEMENT', CODER_FIX: 'IMPLEMENT',
  TRIAGE: 'REVIEW', TEST: 'USER_REVIEW', MANUAL_TEST: 'USER_REVIEW', FINAL_REVIEW: 'USER_REVIEW', ESTIMATE: 'ANSWER',
}
const v6Step = (step: string) => V5_STEPS[step] ?? step

/** demand.json with v6 steps only: the one place that knows the v5 ones. Repeated steps in a row count once. */
export function readDemand(demand: DemandFile): DemandFile {
  const history: { step: string; at: string }[] = []
  let last = ''
  for (const h of demand.history ?? []) {
    // HUMAN_APPROVAL was a wait inside another step
    const step = h.step === 'HUMAN_APPROVAL' ? last || 'USER_REVIEW' : v6Step(h.step)
    if (step !== last) history.push({ ...h, step })
    last = step
  }
  const step = demand.step === 'HUMAN_APPROVAL' ? last || 'USER_REVIEW' : demand.step && v6Step(demand.step)
  return { ...demand, ...(step ? { step } : {}), history }
}

/** Questions and planning open their demand with their own id prefix. */
const PREFIX: [RegExp, DemandKind][] = [[/^(ask|inv|exp)-/, 'question'], [/^(plan|card|ref|kb-review)-/, 'planning']]

/** Development, question, planning or PR review: demand.json does not record the workflow; the id and files tell. */
export function kindOf(demand: DemandFile, files: string[]): DemandKind {
  const prefixed = PREFIX.find(([re]) => re.test(demand.id ?? ''))?.[1]
  if (prefixed) return prefixed
  if (files.some(isPlanFile)) return 'development'
  if ((demand.repos ?? []).some(r => r.pr) || files.some(f => /^diff-pr\d+-/.test(f))) return 'pr-review'
  return files.some(f => /^(survey|refine)-.*\.md$/.test(f)) ? 'planning' : 'development'
}

/** The display name of a demand kind, in the UI language. */
export function kindLabel(kind: DemandKind): string {
  return tk(`kind.${kind}`, kind)
}

/** Phase and stage names are i18n keys (`phase.*`); a context's external step brings its own name. */
type Phase = { name: string; steps: string[] }

const PHASES: Record<DemandKind, Phase[]> = {
  development: [
    { name: 'phase.understanding', steps: ['UNDERSTAND'] },
    { name: 'phase.plan', steps: ['PLAN'] },
    { name: 'phase.yourApproval', steps: ['PLAN_APPROVAL'] },
    { name: 'phase.implementation', steps: ['IMPLEMENT'] },
    { name: 'phase.review', steps: ['REVIEW'] },
    { name: 'phase.yourReview', steps: ['USER_REVIEW'] },
    { name: 'phase.pr', steps: ['PR'] },
    { name: 'phase.done', steps: ['DONE'] },
  ],
  question: [
    { name: 'phase.understanding', steps: ['UNDERSTAND'] },
    { name: 'phase.answer', steps: ['ANSWER', 'USER_REVIEW'] },
    { name: 'phase.done', steps: ['DONE'] },
  ],
  planning: [
    { name: 'phase.understanding', steps: ['UNDERSTAND'] },
    { name: 'phase.plan', steps: ['PLAN', 'PLAN_APPROVAL'] },
    { name: 'phase.answer', steps: ['ANSWER', 'USER_REVIEW'] },
    { name: 'phase.done', steps: ['DONE'] },
  ],
  'pr-review': [
    { name: 'phase.understanding', steps: ['UNDERSTAND'] },
    { name: 'phase.review', steps: ['REVIEW'] },
    { name: 'phase.yourReview', steps: ['USER_REVIEW'] },
    { name: 'phase.done', steps: ['DONE'] },
  ],
}

/** A phase/stage name in the UI language (an external step's own name passes through). */
const nameOf = (name: string) => tk(name, name)

/** The phases of the kind, the current one by the recorded step (a step outside them stays in the previous one). */
export function timeline(kind: DemandKind, demand: DemandFile): TimelineItem[] {
  const phases = PHASES[kind]
  const history = demand.history ?? []
  const phaseOf = (step: string) => phases.findIndex(p => p.steps.includes(step))
  let current = phaseOf(demand.step ?? '')
  if (current < 0) {
    const last = [...history].reverse().find(h => phaseOf(h.step) >= 0)
    current = last ? phaseOf(last.step) : 0
  }
  return phases.map((p, i) => ({
    name: nameOf(p.name),
    state: i < current ? 'done' : i === current ? (demand.step === 'DONE' ? 'done' : 'current') : 'pending',
    visits: history.filter(h => p.steps.includes(h.step)).length,
  }))
}

const WAITING_STEPS = new Set(['PLAN_APPROVAL', 'USER_REVIEW', 'PR', 'ANSWER'])

/** What the demand waits from the user, or null. */
export function waitingFor(step: string | undefined): string | null {
  return step && WAITING_STEPS.has(step) ? tk(`waiting.${step}`, step) : null
}

/** An outside step the context adds (`runtime.json` → `external_steps`), placed before `before`. */
export type ExternalStep = { step: string; name: string; before: string; who?: string }

type Stage = { name: string; group: ProgressStage['group']; steps: string[]; who?: string }

/** The progress bar stages of the demand map: the AiDW ones and, in development, the outside ones (team and QA). */
const aidwStages = (phases: Phase[]): Stage[] => phases.map(p => ({ ...p, group: 'aidw' as const }))
const STAGES: Record<DemandKind, Stage[]> = {
  development: [
    ...aidwStages(PHASES.development.slice(0, -1)),
    { name: 'phase.codeReview', group: 'outside', steps: ['CODE_REVIEW'], who: 'who.team' },
    { name: 'phase.qaTests', group: 'outside', steps: ['QA_TEST'], who: 'who.qa' },
    { name: 'phase.done', group: 'outside', steps: ['DONE'] },
  ],
  'pr-review': aidwStages(PHASES['pr-review']),
  question: aidwStages(PHASES.question),
  planning: aidwStages(PHASES.planning),
}

/**
 * Progress from the demand.json history. An AiDW step right after an outside one (CODE_REVIEW, QA_TEST) is a return:
 * it counts for that outside stage and, until the demand goes back to it, the stage shows "voltou" (returned).
 * Names come out in the UI language.
 */
export function progress(kind: DemandKind, demand: DemandFile, extra: ExternalStep[] = []): Progress {
  const stages = withExternal(STAGES[kind], kind, demand, extra)
  const stageOf = (step: string) => stages.findIndex(s => s.steps.includes(step))
  const history = (demand.history ?? []).map(h => h.step).filter(s => stageOf(s) >= 0)
  const step = demand.step ?? ''
  if (stageOf(step) >= 0 && history.at(-1) !== step) history.push(step)
  const returns: Record<string, number> = {}
  let returnedFrom: string | null = null
  let lastOutside: string | null = null
  for (const s of history) {
    const st = stages[stageOf(s)]
    if (!st) continue
    if (st.group === 'outside' && !st.steps.includes('DONE')) {
      lastOutside = nameOf(st.name)
      returnedFrom = null
    } else if (st.group === 'aidw' && lastOutside) {
      returns[lastOutside] = (returns[lastOutside] ?? 0) + 1
      returnedFrom = lastOutside
      lastOutside = null
    }
  }
  const at = history.length ? stageOf(history.at(-1) ?? '') : 0
  const current = Math.max(0, at)
  const done = demand.step === 'DONE'
  return {
    stages: stages.map((s, i) => ({
      name: nameOf(s.name),
      group: s.group,
      ...(s.who ? { who: nameOf(s.who) } : {}),
      state: done || i < current
        ? 'done'
        : i === current
          ? (s.group === 'outside' ? 'with-team' : 'current')
          : nameOf(s.name) === returnedFrom
            ? 'returned'
            : 'pending',
    })),
    current: nameOf(stages[current]?.name ?? ''),
    index: current + 1,
    total: stages.length,
    returnedFrom,
    returns,
  }
}

/**
 * The context's outside steps enter development only for the demand that goes through them: marked with
 * `demand set --extra-step` or with the step in the history. Each one sits right before its `before` step.
 */
function withExternal(base: Stage[], kind: DemandKind, demand: DemandFile, extra: ExternalStep[]): Stage[] {
  if (kind !== 'development') return base
  const used = new Set([...(demand.extra_steps ?? []), ...(demand.history ?? []).map(h => h.step), demand.step ?? ''])
  const out = [...base]
  for (const e of extra) {
    if (!used.has(e.step)) continue
    const at = out.findIndex(s => s.steps.includes(v6Step(e.before)))
    out.splice(at < 0 ? out.length - 1 : at, 0, { name: e.name, group: 'outside', steps: [e.step], ...(e.who ? { who: e.who } : {}) })
  }
  return out
}

// ---------------------------------------------------------------------------------------------------------------
// Review: findings and triage

type Severity = NonNullable<Finding['severity']>

const SEVERITY: [RegExp, Severity][] = [
  [/CR[IÍ]TICO|CRITICAL/i, 'CRITICO'],
  [/IMPORTANTE|IMPORTANT/i, 'IMPORTANTE'],
  [/SUGEST[AÃ]O|SUGGESTION/i, 'SUGESTAO'],
  [/ELOGIO|PRAISE/i, 'ELOGIO'],
]
const STATUS = /\b(fixed|not_fixed|not fixed|resolved|open|kept|refuted|closed|corrigido|n[aã]o corrigido|resolvido|aberto|mantido|refutado|fechado)\b/i
const HEADING = /^###\s+([RPBSO]\d+-D?\d+)(?:\s*=\s*[RPBSO]\d+-D?\d+)?\s+[—–-]\s+(.*)$/
const CATEGORY = /^(quality|bugs?|security)$/i

const clean = (s: string) => s.replace(/\*\*/g, '').replace(/\s+/g, ' ').trim()
const cut = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)

/** The findings of a review (`review-*-rN.md`): `### R1-01 — IMPORTANTE — bug — `file:line``. */
export function parseFindings(text: string, round: number, file = ''): Finding[] {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const out: Finding[] = []
  for (let i = 0; i < lines.length; i++) {
    const m = HEADING.exec(lines[i] ?? '')
    if (!m) continue
    const id = m[1] ?? ''
    const segments = (m[2] ?? '').split(/\s+[—–]\s+/).map(s => s.trim())
    const severity: Severity | null = /-D\d+$/.test(id)
      ? 'DUVIDA'
      : (SEVERITY.find(([re]) => segments.some(s => re.test(s)))?.[1] ?? null)
    // `file:line`, with or without the backticks
    const isWhere = (s: string) => /`[^`]+`/.test(s) || /^\S+\.\w+:\d+\S*$/.test(s)
    const where = segments.find(isWhere)?.replace(/^.*?`([^`]+)`.*$/, '$1') ?? ''
    const catIdx = segments.findIndex(s => CATEGORY.test(s))
    const category = catIdx < 0 ? '' : categoryOf(segments[catIdx] ?? '')
    if (catIdx >= 0) segments.splice(catIdx, 1)
    // the body, up to the next finding or section
    const body: string[] = []
    for (let j = i + 1; j < lines.length && !/^#{2,3}\s/.test(lines[j] ?? ''); j++) body.push(lines[j] ?? '')
    const bodyText = body.join('\n')
    const status = segments.map(s => STATUS.exec(s)?.[1]).find(Boolean) ?? /\*\*Status:\*\*\s*([^\n]+)/.exec(bodyText)?.[1] ?? ''
    // the rest of the header, never the severity itself ("IMPORTANTE — status: fixed")
    const fromHeading = segments.filter(s => !SEVERITY.some(([re]) => re.test(s)) && !isWhere(s) && !STATUS.test(s)).join(' — ')
    const recommendation = clean(/\*\*(?:Recommendation|Suggested fix):\*\*\s*([^\n]+)/i.exec(bodyText)?.[1] ?? '')
    // without a title in the heading: the problem, the first plain line or the reason of the recommendation
    const what =
      /\*\*(?:What|Problem):\*\*\s*([^\n]+)/i.exec(bodyText)?.[1] ??
      /^-\s*Problem:\s*([^\n]+)/im.exec(bodyText)?.[1] ??
      (fromHeading || (status ? '' : firstProse(body) || (/[—–]\s*(.+)$/.exec(recommendation)?.[1] ?? '')))
    out.push({
      id,
      round,
      file,
      severity,
      where,
      // empty when the round only restates the finding ("— status: fixed"): the snapshot inherits the previous round's title
      title: cut(clean(what), 220),
      status: clean(status).toLowerCase(),
      triage: '',
      before: fenced(bodyText, /\*\*Before:?\*\*:?/i),
      after: fenced(bodyText, /\*\*After:?\*\*:?/i),
      options: [...bodyText.matchAll(/^\s*-?\s*\(([a-z])\)\s+(.+)$/gm)].slice(0, 4).map(o => `(${o[1]}) ${cut(clean(o[2] ?? ''), 400)}`),
      recommendation: cut(recommendation, 240),
      decision: 'pending',
      category,
    })
  }
  return out
}

/** The first line of plain text of a finding's body (not a label, list, table or code). */
function firstProse(body: string[]): string {
  let code = false
  for (const line of body) {
    if (line.startsWith('```')) code = !code
    else if (!code && /^[^\s*\-|>#(`]/.test(line)) return line
  }
  return ''
}

function categoryOf(s: string): Finding['category'] {
  const v = s.toLowerCase()
  return v.startsWith('bug') ? 'bug' : v === 'security' ? 'security' : 'quality'
}

/** The fenced code block (```) right after a label (`**Before:**`), without the fences. */
function fenced(body: string, label: RegExp): string {
  const at = body.search(label)
  if (at < 0) return ''
  const m = /```[^\n]*\n([\s\S]*?)```/.exec(body.slice(at))
  return m ? (m[1] ?? '').replace(/\n$/, '') : ''
}

/** A finding status that says it was fixed or closed ("corrigido", "fechado", "fixed in r2"), never "não corrigido". */
export function isFixedStatus(status: string): boolean {
  return /corrig|fixed|resolv|fechad|closed/i.test(status) && !/(^|\s)(n[aã]o|not)[\s_]/i.test(status)
}

// the triage words are values, written in the context's language
const PENDING = /pending|^\W*user\b|(?:to|ask|with) the user|with you|to decide|waiting|usu[aá]rio|pergunta|com voc[eê]|pendente|aguarda/
const DISCARD = /^\W*(?:discard|drop|won'?t fix|not fixed|rejected|refuted|do not publish|don'?t publish|out of scope|descart|cai\b|n[aã]o corrig|recusad|refutad|n[aã]o public|fora do escopo)/
const KEEP = /^\W*(?:keep|kept|fix|fixed|accept|publish|yes\b|apply|corrig|mantid|manter|aceit|publica|sim\b|aplica)/

/** The decision the triage recorded: kept, discarded or with you (pending, including "goes to the user"). */
export function decisionOf(triage: string): Finding['decision'] {
  const text = triage.toLowerCase()
  if (!text || PENDING.test(text)) return 'pending'
  if (DISCARD.test(text)) return 'discarded'
  if (KEEP.test(text)) return 'kept'
  return 'pending'
}

/** Triage decision by id (`| ID | Decision | Reason |`). */
export function parseTriage(text: string): Record<string, string> {
  const decisions: Record<string, string> = {}
  let header: string[] = []
  for (const line of text.replace(/\r\n/g, '\n').split('\n')) {
    if (!line.startsWith('|')) continue
    const cells = line.split('|').slice(1, -1).map(c => clean(c))
    if (cells[0] === 'ID') {
      header = cells.map(c => c.toLowerCase())
      continue
    }
    const id = /^([RPBSO]\d+-D?\d+)/.exec(cells[0] ?? '')?.[1]
    if (!id) continue
    const col = header.findIndex(h => h.startsWith('decision'))
    const decision = col >= 0 ? cells[col] : cells.slice(1).join(' · ')
    const why = header.indexOf('reason')
    decisions[id] = cut([decision, why >= 0 ? cells[why] : ''].filter(Boolean).join(' — '), 200)
  }
  return decisions
}

/** The rows of a Markdown table, each as {column: cell} by the header (lowercase). */
function tableRows(section: string): Record<string, string>[] {
  const rows = section.split('\n').filter(l => l.trim().startsWith('|'))
  const cells = (l: string) => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim())
  const head = rows[0] ? cells(rows[0]).map(h => clean(h).toLowerCase()) : []
  return rows.slice(2).map(r => Object.fromEntries(cells(r).map((c, i) => [head[i] ?? String(i), c])))
}
const col = (row: Record<string, string>, re: RegExp) => Object.entries(row).find(([k]) => re.test(k))?.[1] ?? ''

const PR_SEVERITY: [RegExp, string][] = [
  [/cr[ií]tic/i, 'CRITICO'],
  [/important/i, 'IMPORTANTE'],
  [/sugest|suggest/i, 'SUGESTAO'],
  [/d[uú]vida|pergunta|question/i, 'DUVIDA'],
  [/pend[eê]ncia|pending/i, 'PENDENCIA'],
]

/** The triage of a PR review in the *pr-triage* reference format; null without the comments table. */
export function parsePrTriage(text: string, file = '', round = 0): PrTriage | null {
  const src = text.replace(/\r\n/g, '\n')
  const rows = tableRows(parseSection(src, /Comments/i)).filter(r => /^C\d+$/.test(clean(col(r, /^c$/))))
  if (!rows.length) return null
  const published = parseSection(src, /^##\s+Published/i)
  const comments: PrComment[] = rows.map(r => {
    const id = clean(col(r, /^c$/))
    const situation = clean(col(r, /status|situation/))
    // the draft: `### C1 — title` followed by the `> …` block
    const at = src.search(new RegExp(`^###\\s+${id}\\b`, 'm'))
    const lines = at < 0 ? [] : src.slice(at).split('\n')
    const heading = lines[0] ?? ''
    const body = lines.slice(1)
    const end = body.findIndex(l => /^#{1,3}\s/.test(l))
    const quote = (end < 0 ? body : body.slice(0, end)).filter(l => l.startsWith('>')).map(l => l.replace(/^>\s?/, ''))
    const sev = col(r, /^sev/)
    const declined = /not published|do not publish|n[aã]o publica/i.test(situation)
    return {
      id,
      pr: clean(col(r, /^pr$/)),
      severity: PR_SEVERITY.find(([re]) => re.test(sev))?.[1] ?? clean(sev).toUpperCase(),
      where: clean(col(r, /file/)).replace(/`/g, ''),
      origins: clean(col(r, /source|origin/)).split(/\s*(?:,|\+| e | and )\s*/).filter(Boolean),
      recommendation: clean(col(r, /recommend/)),
      situation,
      published: (!declined && /published|publicad/i.test(situation)) || new RegExp(`(^|\\W)${id}:`, 'm').test(published),
      declined,
      title: clean(heading.replace(new RegExp(`^###\\s+${id}\\s*[—–-]?\\s*`), '')),
      draft: quote.join('\n').trim(),
    }
  })
  return { file, round, comments, outside: parseSection(src, /Outside the PRs/i) }
}

// ---------------------------------------------------------------------------------------------------------------
// Verification and acceptance criteria

/** `verification.json`, which `aidw.py verify` writes in the demand folder; null without it or when unreadable. */
export function parseVerification(text: string): Verification | null {
  type Raw = Record<string, unknown>
  const list = (v: unknown) => (Array.isArray(v) ? (v.filter(x => x && typeof x === 'object') as Raw[]) : [])
  const str = (v: unknown) => (typeof v === 'string' ? v : '')
  let data: Raw | null
  try {
    data = JSON.parse(text) as Raw | null
  } catch {
    return null
  }
  if (!data || !Array.isArray(data.worktrees)) return null
  return {
    at: str(data.at),
    ok: data.ok === true,
    worktrees: list(data.worktrees).map(w => ({
      name: str(w.path).replace(/\\/g, '/').replace(/\/+$/, '').split('/').pop() || str(w.repo),
      result: w.result === 'passed' || w.result === 'unverified' ? w.result : 'failed',
      reason: str(w.reason),
      commands: list(w.commands).map(c => ({
        kind: str(c.kind),
        command: str(c.command),
        exitCode: typeof c.exit_code === 'number' ? c.exit_code : null,
        seconds: Number(c.duration_s) || 0,
      })),
    })),
  }
}

/** The acceptance criteria of `## Acceptance criteria…` (plan or card summary). */
export function parseCriteria(text: string): { id: string; text: string }[] {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const start = lines.findIndex(l => /^#{2,3}\s+Acceptance criteria/i.test(l))
  if (start < 0) return []
  const level = (/^(#+)/.exec(lines[start] ?? '')?.[1] ?? '##').length
  const out: { id: string; text: string }[] = []
  for (let i = start + 1; i < lines.length; i++) {
    const line = lines[i] ?? ''
    const h = /^(#+)\s/.exec(line)
    if (h && (h[1] ?? '').length <= level) break
    const item = /^\s*(?:[-*]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)(.+)$/.exec(line)
    if (!item?.[1] || /^\s{2,}/.test(line)) continue
    const raw = clean(item[1])
    const id = /^(CA?\d+[a-z]?)\b[:.)\s—–-]*/i.exec(raw)
    out.push({ id: id?.[1]?.toUpperCase() ?? `CA${out.length + 1}`, text: cut(id ? raw.slice(id[0].length) : raw, 220) })
  }
  return out
}

/** Numbered items of a prefix (`RN`, `CN`, `CA`) anywhere in the plan: bullets `- RN1: text` or `| RN1 | text |`. */
export function parseItems(text: string, prefix: 'CA' | 'RN' | 'CN'): { id: string; text: string }[] {
  const out = new Map<string, string>()
  const item = new RegExp(`^\\s*(?:[-*]\\s+(?:\\[[ xX]\\]\\s+)?|\\d+[.)]\\s+)?\\**(${prefix}\\d+[a-z]?)\\**\\s*[:.)—–-]\\s*(.+)$`, 'i')
  const row = new RegExp(`^\\|\\s*\\**(${prefix}\\d+[a-z]?)\\**\\s*\\|\\s*([^|]+)\\|`, 'i')
  for (const line of text.replace(/\r\n/g, '\n').split('\n')) {
    const m = item.exec(line) ?? row.exec(line)
    const id = m?.[1]?.toUpperCase()
    if (!id || out.has(id)) continue
    out.set(id, cut(clean(m?.[2] ?? ''), 220))
  }
  return [...out].map(([id, t]) => ({ id, text: t }))
}

// ---------------------------------------------------------------------------------------------------------------
// Survey

/** The card's points of `points-<id>.md`: `P01 — <point> — origin: …`. */
export function parsePoints(text: string): Point[] {
  const out: Point[] = []
  for (const line of text.replace(/\r\n/g, '\n').split('\n')) {
    const m = /^\s*[-*]?\s*(P\d+)\s*[—–-]\s*(.+?)(?:\s+[—–-]\s+(?:origem|origin):.*)?$/.exec(line)
    if (m) out.push({ id: m[1] ?? '', text: cut(clean(m[2] ?? ''), 200) })
  }
  return out
}

export function parseEstimate(text: string): Estimate {
  const line = /\*\*Estimate:\*\*\s*([^\n]+)/i.exec(text)?.[1] ?? ''
  const pick = (re: RegExp, src = text) => clean(re.exec(src)?.[1] ?? '')
  const total = /\|\s*\**Total dev\**\s*\|\s*\**([^|*\n]+)/i.exec(text)?.[1] ?? ''
  const card = /(?:card (?:is|stays at|é|e|fica em))\s*\**(\d+)\s*SP(\s*(?:or more|ou mais))?/i.exec(text)
  const split = pick(/Total\s*\**\s*≈?\s*(\d+\s*SP)/i)
  return {
    sp: pick(/(\d+(?:\s*[-–]\s*\d+)?|>\s*13)\s*SP\b/i, line) || pick(/\bStory points:\**\s*([^\n—]+)/i),
    hours: pick(/·\s*([\d,.]+\s*[-–]\s*[\d,.]+\s*h)\b/, line),
    complexity: pick(/complexity\s*:?\s*\**([A-Za-zÀ-ú ]+?)\**\s*(?:[·—,\n]|$)/i, line) || pick(/\*\*Complexity:\*\*\s*([^—\n]+)/i),
    confidence: pick(/confidence\s*:?\s*\**([A-Za-zÀ-ú]+)/i, line) || pick(/\*\*Confidence:\*\*\s*([^—\n]+)/i),
    spCard: card ? `${card[1]}${card[2] ? '+' : ''} SP` : '',
    spSplit: split ? `≈ ${split}` : '',
    devDays: clean(total.replace(/≈\s*/, '')),
    risks: parseRisks(text),
  }
}

/** `- **Risks:**` with the text on the line and/or the indented sub-bullets. */
function parseRisks(text: string): string {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const head = /^\s*[-*]\s*\*\*Risks:?\*\*:?\s*/i
  const i = lines.findIndex(l => head.test(l))
  if (i < 0) return ''
  const sub: string[] = []
  for (let j = i + 1; j < lines.length && /^\s+\S/.test(lines[j] ?? ''); j++) sub.push(lines[j] ?? '')
  const indent = Math.min(...sub.map(l => /^\s*/.exec(l)?.[0].length ?? 0))
  return [(lines[i] ?? '').replace(head, '').trim(), ...sub.map(l => l.slice(indent))].filter(Boolean).join('\n')
}

/** "1,5–2" → [1.5, 2]; "3" → [3, 3]. */
function range(s: string): [number, number] | null {
  const nums = [...s.matchAll(/\d+(?:,\d+)?/g)].map(m => Number((m[0] ?? '').replace(',', '.')))
  if (!nums.length) return null
  return [nums[0] ?? 0, nums.at(-1) ?? 0]
}

/** The body of a `## <title>` section up to the next one of the same level or above, without blank lines at the ends. */
export function parseSection(text: string, title: RegExp): string {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const start = lines.findIndex(l => /^##\s/.test(l) && title.test(l))
  if (start < 0) return ''
  const end = lines.findIndex((l, i) => i > start && /^#{1,2}\s/.test(l))
  return lines.slice(start + 1, end < 0 ? undefined : end).join('\n').trim()
}

/** What the card asks: the `**Card:**` paragraph of the survey. */
export function parseCardAsk(text: string): string {
  const m = /\*\*Card:\*\*\s*([\s\S]*?)(?:\n\s*\n|\n\|)/.exec(text.replace(/\r\n/g, '\n'))
  return cut(clean(m?.[1] ?? ''), 600)
}

/** The "Today in the code | For the demand | Status" rows of the survey. */
export function parseCardPoints(text: string): CardPoint[] {
  const out: CardPoint[] = []
  let cols: string[] = []
  for (const line of text.replace(/\r\n/g, '\n').split('\n')) {
    if (!line.startsWith('|')) {
      if (cols.length && line.trim()) cols = []
      continue
    }
    const cells = line.split('|').slice(1, -1).map(c => c.trim())
    const lower = cells.map(c => clean(c).toLowerCase())
    if (lower.some(c => /^today in (?:the )?code/.test(c))) {
      cols = lower
      continue
    }
    if (!cols.length || /^-+$/.test((cells[0] ?? '').replace(/[:\s]/g, ''))) continue
    const col = cols.findIndex(c => /status|situation/.test(c))
    out.push({
      today: cut(clean(cells[0] ?? ''), 260),
      effect: cut(clean(cells[1] ?? ''), 200),
      situation: col >= 0 ? clean(cells[col] ?? '').toLowerCase() : '',
    })
  }
  return out
}

/** The effort blocks (`| Block | Dev (days) |`), without the total and without QA. */
export function parseEffort(text: string): EffortBlock[] {
  const out: EffortBlock[] = []
  let inTable = false
  for (const line of text.replace(/\r\n/g, '\n').split('\n')) {
    if (!line.startsWith('|')) {
      inTable = false
      continue
    }
    const cells = line.split('|').slice(1, -1).map(c => clean(c))
    if (/^block$/i.test(cells[0] ?? '') && /days|\(h\)|hours/i.test(cells[1] ?? '')) {
      inTable = true
      continue
    }
    if (!inTable || /^-+$/.test((cells[0] ?? '').replace(/[:\s]/g, '')) || /^total|^qa\b/i.test(cells[0] ?? '')) continue
    const r = range(cells[1] ?? '')
    if (r) out.push({ name: cut(cells[0] ?? '', 60), min: r[0], max: r[1], label: (cells[1] ?? '').replace(/\s/g, '') })
  }
  return out
}

/** The split recommendation (`| # | Item | SP |`). */
export function parseSplit(text: string): SplitItem[] {
  const out: SplitItem[] = []
  let inTable = false
  for (const line of text.replace(/\r\n/g, '\n').split('\n')) {
    const row = line.trim()
    if (!row.startsWith('|')) {
      if (row) inTable = false
      continue
    }
    const cells = row.split('|').slice(1, -1).map(c => clean(c))
    if (cells[0] === '#' && /^sp$/i.test(cells.at(-1) ?? '')) {
      inTable = true
      continue
    }
    if (!inTable || !/^\d+$/.test(cells[0] ?? '')) continue
    out.push({ n: cells[0] ?? '', text: cut(cells[1] ?? '', 160), sp: cells.at(-1) ?? '' })
  }
  return out
}

/**
 * The questions of the `## Open questions` section: `- **D1. question** context` (the following indented lines are also
 * context), in `**Theme**` groups, with `*For:*` and `*Changes the estimate:*` when there are.
 */
export function parseDoubts(text: string): Doubt[] {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const start = lines.findIndex(l => /^#{2,3}\s+Open questions/i.test(l))
  if (start < 0) return []
  const out: Doubt[] = []
  let group = ''
  const tail = (s: string, re: RegExp) => clean(re.exec(s)?.[1] ?? '')
  const TO = /\*For:\*\s*([^*\n]+?)(?:\s*\*|$)/i
  const AFFECTS = /\*Changes the estimate:\*\s*([^*\n]+?)(?:\s*\*|$)/i
  for (let i = start + 1; i < lines.length && !/^#{1,2}\s/.test(lines[i] ?? ''); i++) {
    const line = lines[i] ?? ''
    const g = /^\s*\*\*([^*]+)\*\*\s*$/.exec(line)
    if (g) {
      group = clean(g[1] ?? '')
      continue
    }
    if (!/^\s*[-*]\s+\*\*D\d+\./.test(line)) continue
    // The bold question may wrap: join the indented lines before looking for the `**` that closes it.
    let item = line.trim()
    while (i + 1 < lines.length && /^\s{2,}\S/.test(lines[i + 1] ?? '') && !/^\s*[-*]\s+\*\*D\d+/.test(lines[i + 1] ?? '')) {
      i += 1
      item += ` ${(lines[i] ?? '').trim()}`
    }
    const d = /^[-*]\s+\*\*D(\d+)\.\s*(.*?)\*\*\s*(.*)$/.exec(item)
    if (!d) continue
    const rest = d[3] ?? ''
    const why = clean(rest.replace(/\*For:\*.*$/i, '').replace(/\*Changes the estimate:\*.*$/i, ''))
    out.push({
      id: `D${d[1]}`,
      // Answered (`**D3.** answer`): the bold only has the number, and the answer is the text of the line.
      question: cut(clean(d[2] ?? '') || why, 240),
      why: d[2] ? cut(why, 320) : '',
      to: tail(rest, TO),
      group,
      affects: tail(rest, AFFECTS),
    })
  }
  return out
}

// ---------------------------------------------------------------------------------------------------------------
// Files

/** The latest file of a family (`review-*-rN.md` → highest N). */
export function latest(files: string[], re: RegExp): { file: string; n: number } | null {
  let best: { file: string; n: number } | null = null
  for (const f of files) {
    const m = re.exec(f)
    if (!m) continue
    const n = Number(m[1] ?? 0)
    if (!best || n > best.n) best = { file: f, n }
  }
  return best
}
