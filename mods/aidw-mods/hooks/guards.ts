// Delegation locks: the orchestrator rules the model may forget, checked before the `Agent` runs.
// Pure (no `$`): register.tsx builds the `DelegationCheck` from runtime.json, routes.json, the demand and the conversation.

import type { DemandKind } from '../types'
import { providerName } from './aidw'
import { t } from './i18n'
import { TERM } from './names'

export type RouteDecision = {
  role: string
  agent: string
  level?: string
  provider?: string
  model?: string
  model_id?: string
  effort?: string
  method?: string
  signals?: string[]
}

export type Runtime = {
  /** {agent: [allowed subagent_type]} — the 7 base agents (plan v4) or legacy variants. */
  variants: Record<string, string[]>
  /** Names of the enabled agents (planner, coder…), as aidw.config.toml calls them. */
  agents: string[]
  /** The role of each enabled agent ({coder: 'coder'}): the name is configurable, the role is not. */
  roles: Record<string, string>
  /** Default model and effort of each base agent (from runtime.json). */
  defaults?: Record<string, { model?: string; effort?: string }>
  /** True in plan v4: delegations are validated against `aidw.py route` (`<demand>/routes.json`). */
  routeMode?: boolean
}

export type DelegationCheck = {
  subagentType: string
  prompt: string
  model?: string
  effort?: string
  /** Latest `aidw.py route` decision for this role in `<demand>/routes.json`, if any. */
  route?: RouteDecision | null
  runtime: Runtime
  /** The user's latest messages in this session (newest last). */
  userPrompts: string[]
}

export type { DemandKind }

const MAX_PROMPT = 6000
const MODEL_WORDS = /\b(opus|sonnet|haiku|fable|modelo|model)\b/i


/** The table agent the variant belongs to (`aidw:coder-medium` → `coder`). */
export function agentOf(subagentType: string, runtime: Runtime): string | null {
  const bare = subagentType.split(':').pop() ?? subagentType
  const byPrefix = runtime.agents
    .filter(a => bare === a || bare.startsWith(`${a}-`))
    .sort((a, b) => b.length - a.length)[0]
  return byPrefix ?? null
}

const said = (check: DelegationCheck, re: RegExp) => check.userPrompts.some(p => re.test(p))

/**
 * The reason to refuse the delegation, or null when it follows the rules. It only judges AiDW agents: a
 * `general-purpose` or any other subagent passes.
 */
export function checkDelegation(check: DelegationCheck): string | null {
  const { runtime, prompt } = check
  const agent = agentOf(check.subagentType, runtime)
  if (!agent) return null
  const bare = check.subagentType.split(':').pop() ?? check.subagentType
  const fix = (why: string) => t('guard.prefix', { why })
  const userAskedModel = said(check, MODEL_WORDS)

  if (!runtime.routeMode && check.model && !userAskedModel) return fix(t('guard.model', { model: check.model }))
  if (!new RegExp(`${TERM.demandFolder}:`).test(prompt)) return fix(t('guard.folder'))
  const allowed = runtime.variants[agent]
  if (!allowed) return fix(t('guard.disabled', { agent }))
  if (!allowed.includes(bare)) {
    return fix(t('guard.variant', { variant: bare, agent, allowed: allowed.map(a => `\`${a}\``).join(', ') }))
  }
  // The route says this role does not run as a subagent (chat or CLI provider): the chat does it or the CLI does.
  // Changing the mode is the way out, not naming a model.
  const method = check.route?.method
  if (method === 'inline' || method === 'cli') {
    return fix(t(method === 'cli' ? 'guard.cli' : 'guard.inline', {
      agent,
      role: runtime.roles[agent] ?? agent,
      provider: providerName(check.route?.provider),
    }))
  }
  if (prompt.length > MAX_PROMPT) return fix(t('guard.long', { n: prompt.length }))

  if (runtime.routeMode && !userAskedModel) {
    const role = runtime.roles[agent] ?? agent
    const route = check.route
    if (!route) return fix(t('guard.noRoute', { role }))
    const def = runtime.defaults?.[agent]
    const routeModels = [route.model, route.model_id].filter((x): x is string => Boolean(x)).map(x => x.toLowerCase())
    const effectiveModel = (check.model ?? def?.model ?? '').toLowerCase()
    if (routeModels.length && effectiveModel && !routeModels.includes(effectiveModel)) {
      return fix(t('guard.routeModel', {
        got: check.model ?? def?.model ?? 'default',
        expected: route.model ?? route.model_id ?? '',
        level: route.level ?? 'standard',
      }))
    }
    const routeEffort = (route.effort ?? '').toLowerCase()
    const effectiveEffort = (check.effort ?? def?.effort ?? '').toLowerCase()
    if (routeEffort && effectiveEffort && effectiveEffort !== routeEffort) {
      return fix(t('guard.routeEffort', {
        got: check.effort ?? def?.effort ?? 'default',
        expected: routeEffort,
        level: route.level ?? 'standard',
      }))
    }
  }
  return null
}
