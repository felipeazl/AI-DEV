// Delegation locks: the orchestrator rules the model may forget, checked before the `Agent` runs.
// Pure (no `$`): register.tsx builds the `DelegationCheck` from runtime.json, routes.json and the conversation.

import { t } from './i18n'

export type RouteDecision = { model?: string; model_id?: string; effort?: string; method?: string }

export type AgentConfig = { role: string; enabled: boolean; model?: string; effort?: string }

/** The agents of runtime.json, by the name aidw.config.toml gives them (the role is fixed, the name is not). */
export type Runtime = Record<string, AgentConfig>

export type DelegationCheck = {
  subagentType: string
  prompt: string
  model?: string
  effort?: string
  /** `active[<role>]` of `<demand>/routes.json`, if any. */
  route?: RouteDecision | null
  runtime: Runtime
  /** The user's latest messages in this session (newest last). */
  userPrompts: string[]
}

const MAX_PROMPT = 6000
const MODEL_WORDS = /\b(opus|sonnet|haiku|fable|modelo|model)\b/i

/** The agent's name without the plugin prefix (`aidw:coder` → `coder`). */
export const bareName = (subagentType: string) => subagentType.split(':').pop() ?? subagentType

/**
 * The reason to refuse the delegation, or null when it follows the rules. It only judges AiDW agents (`aidw:<name>`
 * or a configured name): a `general-purpose` or any other subagent passes.
 */
export function checkDelegation(check: DelegationCheck): string | null {
  const { runtime, prompt, route } = check
  const name = bareName(check.subagentType)
  const agent = Object.prototype.hasOwnProperty.call(runtime, name) ? runtime[name] : undefined
  if (!agent && !check.subagentType.startsWith('aidw:')) return null
  const fix = (why: string) => t('guard.prefix', { why })

  if (!prompt.includes('Demand folder:')) return fix(t('guard.folder'))
  if (!agent) return fix(t('guard.unknown', { agent: name }))
  if (!agent.enabled) return fix(t('guard.disabled', { agent: name }))
  // The route says this role does not run as a subagent. Naming a model is not the way out.
  if (route?.method === 'inline') return fix(t('guard.inline', { agent: name, role: agent.role }))
  if (route?.method === 't3') return fix(t('guard.t3', { agent: name, role: agent.role }))
  if (prompt.length > MAX_PROMPT) return fix(t('guard.long', { n: prompt.length }))
  if (check.userPrompts.some(p => MODEL_WORDS.test(p))) return null
  if (!route) return fix(t('guard.noRoute', { role: agent.role }))

  const models = [route.model, route.model_id].filter((x): x is string => Boolean(x)).map(x => x.toLowerCase())
  const model = check.model ?? agent.model
  if (models.length && model && !models.includes(model.toLowerCase())) {
    return fix(t('guard.routeModel', { got: model, expected: route.model ?? route.model_id ?? '' }))
  }
  const effort = check.effort ?? agent.effort
  if (route.effort && effort && effort.toLowerCase() !== route.effort.toLowerCase()) {
    return fix(t('guard.routeEffort', { got: effort, expected: route.effort.toLowerCase() }))
  }
  return null
}
