// The picture of the demand that the panels and the strip show, built from the folder's files. Pure: `wanted` says
// which files to read, register.tsx reads and hands over the texts, `buildSnapshot` builds it.

import type { Criterion, Doubt, Finding, PrTriage, Repo, Snapshot } from '../types'
import { parseDelegations, parseOrchestrator, roundFor } from './aidw'
import {
  decisionOf,
  isFixedStatus,
  isPlanFile,
  kindOf,
  latest,
  parseCardAsk,
  parseCardPoints,
  parseCriteria,
  parseDoubts,
  parseEffort,
  parseEstimate,
  parseFindings,
  parseItems,
  parsePoints,
  parsePrTriage,
  parseSection,
  parseSplit,
  parseTriage,
  parseVerification,
  progress,
  readDemand,
  timeline,
  waitingFor,
} from './artifacts'
import type { DemandFile, ExternalStep } from './artifacts'
import { t } from './i18n'

const METRICS = 'metrics.md'
const ORCHESTRATOR_METRICS = 'orchestrator-metrics.md'
const VERIFICATION = 'verification.json'

const REVIEW = /^review-.*-r(\d+)\.md$/
const TRIAGE = /^triage-.*-r(\d+)\.md$/
const SUMMARY = /^summary.*\.md$/
const SURVEY = /^survey-.*\.md$/
const POINTS = /^points-.*\.md$/
// the per-card (or per-topic) files of a refinement or an explanation; the batch index has no open questions
const QUESTIONS = /^(?:refine|explain)-.*\.md$/

/** The last file of a family by name. */
const first = (files: string[], re: RegExp) => files.filter(f => re.test(f)).sort().at(-1) ?? null

const planFile = (files: string[]) => files.filter(isPlanFile).sort().at(-1) ?? null

/** The files `buildSnapshot` needs to read. */
export function wanted(files: string[]): string[] {
  const out = new Set<string>()
  for (const f of [METRICS, ORCHESTRATOR_METRICS, VERIFICATION]) if (files.includes(f)) out.add(f)
  for (const f of [planFile(files), ...[SUMMARY, SURVEY, POINTS].map(re => first(files, re))]) if (f) out.add(f)
  for (const f of files) if ([QUESTIONS, REVIEW, TRIAGE].some(re => re.test(f))) out.add(f)
  return [...out]
}

export type SnapshotInput = {
  dir: string
  demand: DemandFile
  files: string[]
  texts: Record<string, string>
  /** Steps outside the context (`runtime.json` → `external_steps`). */
  externalSteps?: ExternalStep[]
}

/** The triage of the last round of a PR review, when it follows the *pr-triage* reference. */
function prTriageOf(files: string[], text: (f: string) => string): PrTriage | null {
  const last = latest(files, TRIAGE)
  return last ? parsePrTriage(text(last.file), last.file, last.n) : null
}

export function buildSnapshot(input: SnapshotInput): Snapshot {
  const { dir, files, texts } = input
  const demand = readDemand(input.demand)
  const text = (f: string | null | undefined) => (f ? (texts[f] ?? '') : '')
  const kind = kindOf(demand, files)
  const step = demand.step ?? 'UNDERSTAND'

  // findings: every round, with each round's triage (the same id comes back in later rounds)
  const findings: Finding[] = []
  const decisions: Record<string, string> = {}
  for (const f of files) {
    const review = REVIEW.exec(f)
    if (review) findings.push(...parseFindings(text(f), Number(review[1]), f))
    const triage = TRIAGE.exec(f)
    if (triage) {
      for (const [id, d] of Object.entries(parseTriage(text(f)))) {
        decisions[`${triage[1]}:${id}`] = d
        decisions[id] ??= d
      }
    }
  }
  for (const f of findings) {
    f.triage = decisions[`${f.round}:${f.id}`] ?? decisions[f.id] ?? ''
    f.decision = decisionOf(f.triage)
    f.recommendation = f.triage || f.recommendation
  }
  // a finding the next round of the same review reports as fixed: "fixed in rN"
  const family = (f: Finding) => f.file.replace(/-r\d+\.md$/, '')
  for (const f of findings) {
    if (f.title) continue
    const earlier = findings.find(g => family(g) === family(f) && g.id === f.id && g.round < f.round && g.title)
    f.title = earlier?.title ?? (f.status ? t('finding.restated', { status: f.status }) : t('finding.noDescription'))
    if (!f.where) f.where = earlier?.where ?? ''
  }
  for (const f of findings) {
    if (isFixedStatus(f.status)) continue
    const later = findings.find(g => family(g) === family(f) && g.id === f.id && g.round > f.round && isFixedStatus(g.status))
    if (later) f.status = t('finding.fixedIn', { round: later.round })
  }
  findings.sort((a, b) => a.round - b.round || a.id.localeCompare(b.id))

  // criteria from the plan (development) or the card summary; rules and scenarios from the plan
  const plan = text(planFile(files))
  const fromPlan = parseCriteria(plan)
  const section = fromPlan.length ? fromPlan : parseCriteria(text(first(files, SUMMARY)))
  const criteria: Criterion[] = []
  for (const k of ['CA', 'RN', 'CN'] as const) {
    const items = parseItems(plan, k)
    for (const it of items.length || k !== 'CA' ? items : section) criteria.push({ id: it.id, kind: k, text: it.text })
  }

  const survey = text(first(files, SURVEY))
  const repos: Repo[] = (demand.repos ?? []).map(r => ({
    name: (r.repo ?? r.path ?? '').replace(/\\/g, '/').split('/').pop() ?? '',
    path: (r.path ?? '').replace(/\\/g, '/'),
    branch: r.branch ?? '',
    base: r.base ?? '',
    pr: r.pr ?? '',
    source: r.source ?? '',
  }))
  const delegations = parseDelegations(text(METRICS))

  return {
    dir,
    id: demand.id ?? dir.split('/').pop() ?? dir,
    title: demand.title ?? '',
    kind,
    step,
    status: demand.status ?? 'active',
    note: (demand.note ?? '').trim(),
    summary: (demand.summary ?? '').trim(),
    waiting: waitingFor(step),
    timeline: timeline(kind, demand),
    progress: progress(kind, demand, input.externalSteps),
    repos,
    round: roundFor(files, demand.loop),
    delegations,
    tokens: delegations.reduce((n, d) => n + d.tokens, 0),
    orchestrator: parseOrchestrator(text(ORCHESTRATOR_METRICS)),
    findings,
    prTriage: kind === 'pr-review' ? prTriageOf(files, f => text(f)) : null,
    criteria,
    verification: parseVerification(text(VERIFICATION)),
    points: parsePoints(text(first(files, POINTS))),
    cardAsk: parseCardAsk(survey),
    cardPoints: parseCardPoints(survey),
    effort: parseEffort(survey),
    split: parseSplit(survey),
    estimate: survey ? parseEstimate(survey) : null,
    doubts: survey ? parseDoubts(survey) : questionsOf(files.filter(f => QUESTIONS.test(f)).sort(), f => text(f)),
    touches: parseSection(survey, /Where the change touches/i),
  }
}

/**
 * The questions of a refinement or an explanation: one file per card or topic. With more than one, each question
 * carries its card (`us-1234 D2`) and the card leads its theme, so the answered ones still read as answered.
 */
function questionsOf(files: string[], text: (f: string) => string): Doubt[] {
  const per = files.map(f => ({ card: f.replace(/^(?:refine|explain)-/, '').replace(/\.md$/, ''), doubts: parseDoubts(text(f)) }))
  const many = per.filter(p => p.doubts.length).length > 1
  return per.flatMap(p => p.doubts.map(d => many ? { ...d, id: `${p.card} ${d.id}`, group: `${p.card} · ${d.group}` } : d))
}

/** The phase the demand is in, by the timeline name (Review, Final review…). */
export function phaseOf(s: Snapshot): string {
  return s.timeline.find(x => x.state === 'current')?.name ?? s.timeline.filter(x => x.state === 'done').at(-1)?.name ?? s.step
}

/** The agent `state` in words: "review_changes_requested" → "requested changes". */
export function stateLabel(state: string): string {
  const s = state.toLowerCase()
  if (!s || s === '—') return '—'
  if (s === 'missing_state') return t('state.missing')
  if (/changes_requested|findings/.test(s)) return /audit/.test(s) ? t('state.foundProblems') : t('state.changesRequested')
  if (/approved/.test(s)) return t('state.approved')
  if (/clean/.test(s)) return t('state.clean')
  if (/blocked/.test(s)) return t('state.blocked')
  if (/requires_approval|needs_input|question/.test(s)) return t('state.needsYou')
  if (/fail|error/.test(s)) return t('state.failed')
  if (/complete|done|ok$/.test(s)) return t('state.complete')
  return state
}

/** A short note about the demand, put back in the context after a compaction (in the chat language). */
export function stateNote(s: Snapshot): string {
  const open = s.findings.filter(f => f.round === s.round && /CRITICO|IMPORTANTE/.test(f.severity ?? '') && !isFixedStatus(f.status))
  return [
    t('note.title', { id: s.id }),
    t('note.use', { kind: s.kind, step: s.step, waiting: s.waiting ? t('note.waiting', { what: s.waiting }) : '' }),
    t('note.folder', { dir: s.dir, worktrees: s.repos.length ? t('note.worktrees', { list: s.repos.map(r => `${r.name} → ${r.path}`).join(', ') }) : '' }),
    s.round ? t('note.loop', { round: s.round }) : '',
    open.length ? t('note.open', { list: open.map(f => `${f.id} ${f.severity}`).join(', ') }) : '',
    t('note.delegations', { n: s.delegations.length, tokens: s.tokens }),
  ]
    .filter(Boolean)
    .join('\n')
}

