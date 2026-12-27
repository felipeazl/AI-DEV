import { describe, expect, test } from 'claude-code/testing'

import { agentOf, checkDelegation } from '../hooks/guards'
import type { DelegationCheck, Runtime } from '../hooks/guards'
import { setLang } from '../hooks/i18n'

// These tests keep the old Portuguese UI strings and artifacts (compatibility); the English ones are in i18n.test.ts.
setLang('pt-BR')

const RUNTIME: Runtime = {
  variants: {
    planejador: ['planejador', 'planejador-medium'],
    codificador: ['codificador', 'codificador-medium'],
    revisor: ['revisor', 'revisor-medium', 'revisor-low'],
  },
  agents: ['planejador', 'codificador', 'revisor'],
  roles: { planejador: 'planner', codificador: 'coder', revisor: 'reviewer' },
}
const PROMPT = 'Tarefa: C:/d/us-1/plan-us-1.md, entrega E1. Pasta da demanda: C:/d/us-1.'
const base = (over: Partial<DelegationCheck> = {}): DelegationCheck => ({
  subagentType: 'aidw:codificador',
  prompt: PROMPT,
  runtime: RUNTIME,
  userPrompts: ['/aidw go 1'],
  ...over,
})

describe('travas da delegação', () => {
  test('delegação certa passa', async () => {
    expect(checkDelegation(base())).toBe(null)
    expect(checkDelegation(base({ subagentType: 'aidw:revisor-medium' }))).toBe(null)
  })

  test('agente fora do AiDW passa', async () => {
    expect(checkDelegation(base({ subagentType: 'general-purpose', prompt: 'x' }))).toBe(null)
  })

  test('variante pertence ao agente', async () => {
    expect(agentOf('aidw:codificador-medium', RUNTIME)).toBe('codificador')
    expect(agentOf('revisor-low', RUNTIME)).toBe('revisor')
    expect(agentOf('Explore', RUNTIME)).toBe(null)
  })

  test('model sem o usuário pedir é recusado; com o pedido passa', async () => {
    expect(checkDelegation(base({ model: 'sonnet' }))).toContain('não passe `model`')
    expect(checkDelegation(base({ model: 'sonnet', userPrompts: ['use Sonnet no codificador'] }))).toBe(null)
  })

  test('sem pasta da demanda; o nível não é mais pedido', async () => {
    expect(checkDelegation(base({ prompt: 'Tarefa: x.md.' }))).toContain('falta a pasta')
    expect(checkDelegation(base({ prompt: 'Tarefa: x.md. Pasta da demanda: C:/d/us-1.' }))).toBe(null)
  })

  test('variante fora da tabela Agents and effort', async () => {
    const why = checkDelegation(base({ subagentType: 'aidw:codificador-high' }))
    expect(why).toContain('não está na tabela Agents and effort')
    expect(why).toContain('`codificador-medium`')
    expect(checkDelegation(base({ subagentType: 'aidw:planejador-medium' }))).toBe(null)
  })

  test('agente desligado', async () => {
    const runtime = { ...RUNTIME, agents: [...RUNTIME.agents, 'qa'] }
    expect(checkDelegation(base({ runtime, subagentType: 'aidw:qa' }))).toContain('desligado')
  })

  test('prompt grande', async () => {
    expect(checkDelegation(base({ prompt: PROMPT + ' x'.repeat(4000) }))).toContain('por caminho')
  })

  test('sem limite de rodadas: a demanda itera até terminar (painel v4)', async () => {
    expect(checkDelegation(base({ subagentType: 'aidw:codificador-medium', prompt: PROMPT + ' Rodada 9 da revisão.' }))).toBe(null)
  })
})

describe('travas da delegação pelo route (plano v4)', () => {
  const V4_RUNTIME: Runtime = {
    variants: { planejador: ['planejador'], codificador: ['codificador'], revisor: ['revisor'] },
    agents: ['planejador', 'codificador', 'revisor'],
    roles: { planejador: 'planner', codificador: 'coder', revisor: 'reviewer' },
    defaults: {
      planejador: { model: 'sonnet', effort: 'high' },
      codificador: { model: 'sonnet', effort: 'high' },
      revisor: { model: 'sonnet', effort: 'high' },
    },
    routeMode: true,
  }
  const v4 = (over: Partial<DelegationCheck> = {}): DelegationCheck => ({
    subagentType: 'aidw:codificador',
    prompt: PROMPT,
    runtime: V4_RUNTIME,
    userPrompts: ['/aidw go 1'],
    ...over,
  })

  test('recusa delegação sem saída do route', async () => {
    expect(checkDelegation(v4({ route: null }))).toContain('aidw.py route --role coder')
  })

  test('aceita quando modelo e effort batem com o route', async () => {
    const route = { role: 'coder', agent: 'codificador', level: 'complex', model: 'opus', model_id: 'opus', effort: 'medium' }
    expect(checkDelegation(v4({ route, model: 'opus', effort: 'medium' }))).toBe(null)
    // when route matches the base agent's default, omitting model/effort also passes
    const std = { role: 'coder', agent: 'codificador', level: 'standard', model: 'sonnet', model_id: 'sonnet', effort: 'high' }
    expect(checkDelegation(v4({ route: std }))).toBe(null)
  })

  test('recusa modelo ou effort divergentes do route (inclusive omitir quando difere do padrão)', async () => {
    const route = { role: 'coder', agent: 'codificador', level: 'complex', model: 'opus', model_id: 'opus', effort: 'medium' }
    expect(checkDelegation(v4({ route, model: 'sonnet', effort: 'medium' }))).toContain('modelo `sonnet` diverge')
    expect(checkDelegation(v4({ route, model: 'opus', effort: 'high' }))).toContain('effort `high` diverge')
    expect(checkDelegation(v4({ route }))).toContain('modelo `sonnet` diverge')
  })

  test('pedido explícito de modelo pelo usuário libera a trava do route', async () => {
    const route = { role: 'coder', agent: 'codificador', level: 'standard', model: 'sonnet', model_id: 'sonnet', effort: 'high' }
    expect(checkDelegation(v4({ route, model: 'opus', effort: 'medium', userPrompts: ['use Opus no codificador'] }))).toBe(null)
  })

  test('modo CLI: papel do chat ou da CLI não roda como subagente, nem com modelo pedido', async () => {
    const route = { role: 'coder', agent: 'codificador', model: 'opencode-go/deepseek-v4.1-flash', effort: 'high' }
    const msg = checkDelegation(v4({ route: { ...route, method: 'cli' } })) ?? ''
    expect(msg).toContain('delegate --provider opencode --agent coder')
    expect(msg).not.toContain('DeepSeek')
    expect(checkDelegation(v4({ route: { ...route, method: 'cli' }, userPrompts: ['use o modelo opus'] }))).toContain('--provider opencode')
    expect(checkDelegation(v4({ route: { role: 'coder', agent: 'codificador', provider: 'codex', method: 'cli' } }))).toContain('delegate --provider codex --agent coder')
    expect(checkDelegation(v4({ route: { role: 'coder', agent: 'codificador', provider: 'gemini', method: 'cli' } }))).toContain('delegate --provider antigravity --agent coder')
    expect(checkDelegation(v4({ route: { ...route, method: 'inline' } }))).toContain('roda neste chat')
  })

  test('variante antiga com sufixo é recusada no modo de 6 agentes', async () => {
    const route = { role: 'coder', agent: 'codificador', level: 'light', model: 'sonnet', model_id: 'sonnet', effort: 'medium' }
    expect(checkDelegation(v4({ subagentType: 'aidw:codificador-medium', route }))).toContain('não está na tabela')
  })
})
