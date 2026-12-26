import { describe, expect, test } from 'claude-code/testing'

import {
  decisionOf,
  parseCardAsk,
  parseCardPoints,
  parseCoverage,
  parseDoubts,
  parseEffort,
  parseEstimate,
  parseFindings,
  parseItems,
  parsePrTriage,
  parseTestScript,
  parseSection,
  parseSplit,
  progress,
} from '../hooks/artifacts'
import { buildSnapshot, stateLabel } from '../hooks/snapshot'
import { C, reviewRounds, roundName, svgDoc, timeLeft, viewFor, visibleTabs } from '../hooks/views'
import { setLang } from '../hooks/i18n'

// These tests keep the old Portuguese UI strings and artifacts (compatibility); the English ones are in i18n.test.ts.
setLang('pt-BR')

const steps = (...s: string[]) => ({ step: s.at(-1), history: s.map(step => ({ step, at: '' })) })

describe('progresso do Mapa da demanda', () => {
  test('etapas do AiDW e de fora, com a atual', async () => {
    const p = progress('development', steps('UNDERSTAND', 'IMPLEMENT', 'REVIEW', 'PR'))
    expect([p.current, p.index, p.total]).toEqual(['PR', 8, 11])
    expect(p.stages.map(s => s.name)).toEqual([
      'Entendimento', 'Plano', 'Sua aprovação', 'Implementação', 'Revisão', 'Sua revisão', 'Testes', 'PR', 'Code review', 'Testes QA', 'Concluída',
    ])
    expect(p.stages.map(s => s.state)).toEqual([...Array(7).fill('done'), 'current', 'pending', 'pending', 'pending'])
    expect(progress('development', steps('FINAL_REVIEW')).current).toBe('PR')
    expect(progress('development', steps('PLAN_APPROVAL')).current).toBe('Sua aprovação')
  })

  test('com o time e de volta do Code review', async () => {
    const withTeam = progress('development', steps('IMPLEMENT', 'PR', 'CODE_REVIEW'))
    expect(withTeam.stages.find(s => s.name === 'Code review')?.state).toBe('with-team')
    const back = progress('development', steps('IMPLEMENT', 'PR', 'CODE_REVIEW', 'CODER_FIX'))
    expect([back.current, back.returnedFrom, back.returns['Code review']]).toEqual(['Revisão', 'Code review', 1])
    expect(back.stages.find(s => s.name === 'Code review')?.state).toBe('returned')
    const qa = progress('development', steps('PR', 'CODE_REVIEW', 'CODER_FIX', 'CODE_REVIEW', 'QA_TEST'))
    expect([qa.current, qa.returnedFrom, qa.returns['Code review']]).toEqual(['Testes QA', null, 1])
  })

  test('pronto marca tudo como feito', async () => {
    const p = progress('development', steps('PR', 'DONE'))
    expect(p.stages.every(s => s.state === 'done')).toBe(true)
  })

  test('etapa de fora do contexto: só na demanda que passa por ela, antes da etapa indicada', async () => {
    // flow v3: UX validates by the screenshots after the tests and before the PR
    const ux = [{ step: 'UX_VALIDATION', name: 'Validação UX', before: 'PR', who: 'o UX' }]
    const names = (p: ReturnType<typeof progress>) => p.stages.map(s => s.name)
    expect(names(progress('development', steps('IMPLEMENT'), ux))).not.toContain('Validação UX')
    const marked = progress('development', { ...steps('IMPLEMENT'), extra_steps: ['UX_VALIDATION'] }, ux)
    expect(names(marked).slice(6, 9)).toEqual(['Testes', 'Validação UX', 'PR'])
    expect(marked.total).toBe(12)
    const withUx = progress('development', steps('TEST', 'UX_VALIDATION'), ux)
    expect(withUx.stages.find(s => s.name === 'Validação UX')).toEqual({ name: 'Validação UX', group: 'outside', who: 'o UX', state: 'with-team' })
    const back = progress('development', steps('TEST', 'UX_VALIDATION', 'CODER_FIX'), ux)
    expect([back.current, back.returnedFrom, back.returns['Validação UX']]).toEqual(['Revisão', 'Validação UX', 1])
    expect(progress('pr-review', steps('UX_VALIDATION'), ux).stages.map(s => s.name)).not.toContain('Validação UX')
  })
})

describe('critérios, regras e cenários', () => {
  test('itens numerados e cobertura', async () => {
    const plan = ['## Critérios de aceite', '- CA1: abre a rota', '## Regras de negócio', '- RN1: IP na 3ª posição', '| CN1 | A1 pelo App | x |'].join('\n')
    expect(parseItems(plan, 'RN')).toEqual([{ id: 'RN1', text: 'IP na 3ª posição' }])
    expect(parseItems(plan, 'CN')).toEqual([{ id: 'CN1', text: 'A1 pelo App' }])
    const matrix = '| CA | Cenário | Passos |\n|---|---|---|\n| CA1 | CN2 — A1 online | 1. emitir |'
    expect(parseItems(matrix, 'CN')).toEqual([{ id: 'CN2', text: 'A1 online' }])
    const cov = parseCoverage('| ID | Status | Evidência |\n|---|---|---|\n| CA1 | coberto | E2E |\n| RN1 | Implementado | x.cs |\n')
    expect(cov).toEqual({ CA1: 'covered', RN1: 'implemented' })
  })

  test('snapshot junta plano e cobertura: o arquivo antigo ou o status derivado (fluxo v3)', async () => {
    const plan = [
      '# Plano v1', '## Critérios de aceite', '- CA1: abre', '- CA2: fecha', '## Regras de negócio', '- RN1: regra',
      '## Deliveries', '### E1 — Front: abre e fecha', '- Covers: CA1, RN1 · Depends on: —',
    ].join('\n')
    const build = (step: string, extra: Record<string, string> = {}) => {
      const all: Record<string, string> = {
        'demand.json': JSON.stringify({ id: 'us-1', step, summary: 'Resumo' }), 'plan-us-1.md': plan, ...extra,
      }
      return buildSnapshot({ dir: 'C:/x/us-1', demand: JSON.parse(all['demand.json'] ?? '{}'), files: Object.keys(all), texts: all })
    }
    const status = (s: ReturnType<typeof build>) => s.coverage.map(c => `${c.id}:${c.status}`)
    const before = build('IMPLEMENT')
    expect([before.summary, before.coverageRecorded, status(before)]).toEqual(['Resumo', true, ['CA1:missing', 'CA2:missing', 'RN1:missing']])
    // past implementation: what the deliveries cover is implemented
    expect(status(build('REVIEW'))).toEqual(['CA1:implemented', 'CA2:missing', 'RN1:implemented'])
    // a test script step with ✅ covers its criterion
    const roteiro = '## Login\n| Passo | Critério | Como | O que fazer | Esperado | Evidência | Resultado |\n|---|---|---|---|---|---|---|\n' +
      '| P01 | CA1 | auto-browser | abrir | abre | print | ✅ abriu |\n| P02 | CA2 | manual | fechar | fecha | print | |\n'
    const tested = build('MANUAL_TEST', { 'test-script-us-1.md': roteiro })
    expect(status(tested)).toEqual(['CA1:covered', 'CA2:missing', 'RN1:implemented'])
    expect(tested.manual.map(m => `${m.id}:${m.criteria.join(',')}:${m.how}`)).toEqual(['P01:CA1:auto-browser', 'P02:CA2:manual'])
    // demanda antiga: o cobertura-<id>.md continua valendo
    const old = build('REVIEW', { 'coverage-us-1.md': '| CA1 | coberto | e2e |\n| RN1 | implementado | — |' })
    expect(status(old)).toEqual(['CA1:covered', 'CA2:missing', 'RN1:implemented'])
  })
})

describe('revisão V2', () => {
  test('antes e depois, opções e recomendação do revisor', async () => {
    const review = [
      '### R1-02 — SUGESTAO — `Utils/Saneador.cs:23`',
      '**O quê:** dois bool de controle.',
      '**Antes:**',
      '```csharp',
      'Sanear(ip, false, false);',
      '```',
      '**Depois:**',
      '```csharp',
      'Sanear(ip, TipoDado.EnderecoIp);',
      '```',
      '### R1-D1 — Estrutura do projeto de teste',
      '- (a) Manter a convenção do repositório',
      '- (b) Alinhar ao Guideline',
      '**Recomendação:** (a).',
    ].join('\n')
    const [f, d] = parseFindings(review, 1, 'review', 'review-us-1-r1.md')
    expect([f?.before, f?.after, f?.file]).toEqual(['Sanear(ip, false, false);', 'Sanear(ip, TipoDado.EnderecoIp);', 'review-us-1-r1.md'])
    expect(d?.options).toEqual(['(a) Manter a convenção do repositório', '(b) Alinhar ao Guideline'])
    expect(d?.recommendation).toBe('(a).')
  })

  test('decisão pela triagem', async () => {
    expect(decisionOf('Corrigir: summary na classe')).toBe('kept')
    expect(decisionOf('Cai — o card já tem as PRs')).toBe('discarded')
    expect(decisionOf('Mantida, vai ao usuário/Tech Lead')).toBe('pending')
    expect(decisionOf('')).toBe('pending')
  })

  test('rodadas por arquivo e "corrigido na rN"', async () => {
    const all: Record<string, string> = {
      'demand.json': JSON.stringify({ id: 'it-9', step: 'REVIEW' }),
      'review-it-9-r1.md': '### R1-01 — IMPORTANTE — `a.cs:1`\n**O quê:** falta summary\n',
      'review-it-9-r2.md': '### R1-01 — IMPORTANTE — status: fixed\n',
      'review-otimizacao-it-9-r1.md': '### R1-01 — SUGESTAO — `b.cs:2`\n**O quê:** duplicado\n',
      'triage-it-9-r1.md': '| ID | Sev. | Decisão |\n|---|---|---|\n| R1-01 | IMPORTANTE | Corrigir |\n',
    }
    const s = buildSnapshot({ dir: 'C:/x/it-9', demand: JSON.parse(all['demand.json'] ?? '{}'), files: Object.keys(all), texts: all })
    expect(reviewRounds(s).map(r => r.label)).toEqual(['Código r1', 'Código r2', 'Otimização r1'])
    const r1 = s.findings.find(f => f.file === 'review-it-9-r1.md')
    expect([r1?.status, r1?.decision, r1?.title]).toEqual(['corrigido na r2', 'kept', 'falta summary'])
    const fixed = s.findings.find(f => f.file === 'review-it-9-r2.md')
    expect(fixed?.title).not.toContain('IMPORTANTE')
    expect(roundName(s.findings.find(f => f.file.startsWith('review-otim')) ?? r1!)).toBe('Otimização')
    const named = (file: string) => roundName({ ...r1!, file })
    expect([named('review-T3-a3-r1.md'), named('review-us-131190-r2.md'), named('review-otimizacao-101662-r1.md')])
      .toEqual(['T3-a3', 'Código', 'Otimização'])
    const [o] = parseFindings('### O1-02 — REDUZIR — `Utils/Saneador.cs:1-110`\n**O quê:** enxugar', 1, 'review', 'review-otimizacao-x-r1.md')
    expect([o?.id, o?.severity, o?.where]).toEqual(['O1-02', 'SUGESTAO', 'Utils/Saneador.cs:1-110'])
  })
})

describe('teste manual V2', () => {
  test('seções, preparação e passos removidos', async () => {
    const text = [
      '## 0. Preparação',
      '| # | Passo | Quem | Resultado |',
      '|---|---|---|---|',
      '| P0 | VPN conectada | usuário | |',
      '## 1. Critérios do card',
      '| # | Cenário | Passo | Esperado | Resultado |',
      '|---|---|---|---|---|',
      '| T1 | rota | abrir /fast | máscara | ✅ ok |',
      '| T5 | removido na v5 | fora do escopo | — | |',
    ].join('\n')
    const steps2 = parseTestScript(text)
    expect(steps2.map(s => [s.id, s.section, s.removed, s.result])).toEqual([
      ['P0', 'Preparação', false, ''],
      ['T1', 'Critérios do card', false, '✅'],
      ['T5', 'Critérios do card', true, ''],
    ])
  })
})

describe('levantamento V2', () => {
  const lev = [
    '## 1. O que o card pede × o que existe',
    '**Card:** integrar o App ao WebApp. **Sem critérios de aceite.**',
    '',
    '| Hoje no código | Efeito para a demanda |',
    '|---|---|',
    '| Nuvem só pelo PayGate | Nenhum outro PSP entra |',
    '| Cadastro em si | **Não mudam**: a origem é que muda. |',
    '| OldPay só como tipo | Nada a reaproveitar. |',
    '',
    '## 3. Esforço e story points',
    '| Bloco | Dev (dias) |',
    '|---|---|',
    '| PoC no Gateway | 1–2 |',
    '| Banco | 0,5–1 |',
    '| **Total dev** | **≈ 12–18 dias** |',
    '| QA integrado (por PSP) | 3–5 |',
    '',
    '- **Como está, o card é 21 SP ou mais**, grande demais.',
    '| # | Item | SP |',
    '|---|---|---|',
    '| 1 | Spike do Gateway | 3 |',
    '| 2 | Back | 13 |',
    '  Total **≈ 29 SP**.',
    '- **Nível AiDW: complexa** (externo).',
    '## 4. Dúvidas sobre o card',
    '**Escopo e produto**',
    '- **D1. Qual é o produto?** O título fala em V1,',
    '  e a Feature em PayGate. *Para:* PO',
    '- **D3. PayGate passa pelo Gateway?** Migrar padroniza. *Muda a estimativa:* +3 SP se migrar',
    '**Regras**',
    '- **D14. Critérios de aceite:** o card não tem nenhum.',
    '## 5. Riscos',
  ].join('\n')

  test('card × código, esforço, quebra e números', async () => {
    expect(parseCardAsk(lev)).toBe('integrar o App ao WebApp. Sem critérios de aceite.')
    expect(parseCardPoints(lev).map(p => p.situation)).toEqual(['precisa mudar', 'não muda', 'nada a reaproveitar'])
    expect(parseEffort(lev)).toEqual([
      { name: 'PoC no Gateway', min: 1, max: 2, label: '1–2' },
      { name: 'Banco', min: 0.5, max: 1, label: '0,5–1' },
    ])
    expect(parseSplit(lev).map(i => [i.n, i.sp])).toEqual([['1', '3'], ['2', '13']])
    const e = parseEstimate(lev)
    expect([e.spCard, e.spSplit, e.devDays, e.qaDays, e.level]).toEqual(['21+ SP', '≈ 29 SP', '12–18 dias', '3–5', 'complexa'])
  })

  test('modelo da referência: esforço em horas e situação explícita', async () => {
    const ref = [
      '## Card × código',
      '| Hoje no código | Para a demanda | Situação |',
      '|---|---|---|',
      '| Usa sempre `Accounts[0]` | O Gateway usa account_alias | precisa mudar |',
      '## Estimativa',
      '| Bloco | Dev (h) |',
      '|---|---|',
      '| Back | 16–24 |',
      '| **Total dev** | **24–40 h** |',
      '| QA integrado | 8–12 h |',
      '- **Story points:** 8 — dois sistemas',
      '- **Nível AiDW:** padrao · **Passadas extras:** segurança',
    ].join('\n')
    expect(parseCardPoints(ref)).toEqual([{ today: 'Usa sempre `Accounts[0]`', effect: 'O Gateway usa account_alias', situation: 'precisa mudar' }])
    expect(parseEffort(ref)).toEqual([{ name: 'Back', min: 16, max: 24, label: '16–24' }])
    const e = parseEstimate(ref)
    expect([e.sp, e.devDays, e.qaDays, e.level, e.passes]).toEqual(['8', '24–40 h', '8–12 h', 'padrao', 'segurança'])
  })

  test('dúvidas em grupos, com contexto de várias linhas, para quem e o que muda', async () => {
    const d = parseDoubts(lev)
    expect(d.map(x => [x.id, x.group, x.to, x.affects])).toEqual([
      ['D1', 'Escopo e produto', 'PO', ''],
      ['D3', 'Escopo e produto', '', '+3 SP se migrar'],
      ['D14', 'Regras', '', ''],
    ])
    expect(d[0]?.why).toBe('O título fala em V1, e a Feature em PayGate.')
  })

  test('pergunta que quebra de linha e respondida só com o número em negrito', async () => {
    const text = [
      '## Dúvidas',
      '**Escopo**',
      '- **D1. O limite vale por protocolo, guardado no servidor, para que reabrir o link não',
      '  zere a contagem?** Hoje recarregar zera. *Para:* Tech Lead *Muda a estimativa:* −8 SP',
      '- **D2. Tablet conta como celular?** Dois jeitos hoje. *Para:* PO',
      '**Respondidas em 03/11**',
      '- **D3.** O limite é 10, fora da',
      '  demanda (usuário, 03/11). *Para:* Tech Lead',
    ].join('\n')
    expect(parseDoubts(text).map(x => [x.id, x.group, x.question, x.why, x.to, x.affects])).toEqual([
      ['D1', 'Escopo', 'O limite vale por protocolo, guardado no servidor, para que reabrir o link não zere a contagem?', 'Hoje recarregar zera.', 'Tech Lead', '−8 SP'],
      ['D2', 'Escopo', 'Tablet conta como celular?', 'Dois jeitos hoje.', 'PO', ''],
      ['D3', 'Respondidas em 03/11', 'O limite é 10, fora da demanda (usuário, 03/11).', '', 'Tech Lead', ''],
    ])
  })
})

describe('cores', () => {
  test('o painel usa chaves do tema; o SVG leva a paleta clara e a escura', async () => {
    for (const v of Object.values(C)) expect(v).toMatch(/^[a-z][A-Za-z]+$/)
    const doc = svgDoc(10, 6, '<rect class="f-promptBorder"/>')
    expect(doc).toContain('.f-promptBorder{fill:#e4e2da}')
    expect(doc).toContain('@media (prefers-color-scheme: dark){')
    expect(doc).toContain('.f-promptBorder{fill:#3a3937}')
    for (const v of new Set(Object.values(C))) expect(doc).toContain(`.f-${v}{`)
  })
})

describe('painel v3', () => {
  test('seção do levantamento até a próxima seção', async () => {
    const text = ['# L', '', '## Onde a mudança toca', '- **App**: lê as frases', '  - teste', '', '## Estimativa', 'x'].join('\n')
    expect(parseSection(text, /Onde a mudan[çc]a toca/i)).toBe('- **App**: lê as frases\n  - teste')
    expect(parseSection(text, /Riscos/)).toBe('')
  })

  test('triagem de PR: comentários e publicados pela seção Publicado', async () => {
    const t = parsePrTriage(
      [
        '## Comentários propostos', '| C | Origem | Sev. | PR | Arquivo:linha | Recomendação |', '|---|---|---|---|---|---|',
        '| C1 | R1-01 + B1-01 | IMPORTANTE | 8197 | `x.cs:5183` | publicar |', '| C5 | R1 pendências | pendências QA | 8197 | geral | publicar |', '',
        '## Publicado', '- C1: PR 8197, thread 23720, `/x.cs:5183`.',
      ].join('\n'),
      'triage-us-1-r1.md',
      1,
    )
    expect(t?.comments.map(c => [c.id, c.pr, c.severity, c.where, c.origins.join(','), c.published])).toEqual([
      ['C1', '8197', 'IMPORTANTE', 'x.cs:5183', 'R1-01,B1-01', true],
      ['C5', '8197', 'PENDENCIA', 'geral', 'R1 pendências', false],
    ])
    expect(parsePrTriage('## Votos sugeridos\n- 8197: -5')).toBeNull()
  })

  test('missing_state vira "sem state"', async () => {
    expect(stateLabel('missing_state')).toBe('sem state')
  })

  test('abas sem dados ficam ocultas; a Geral fica sempre', async () => {
    const s = buildSnapshot({ dir: 'C:/x/us-1', demand: { id: 'us-1', step: 'IMPLEMENT' }, files: [], texts: {} })
    expect(visibleTabs(s, 'general').map(([id]) => id)).toEqual(['general'])
    expect(visibleTabs(s, 'metrics')).toEqual([])
    expect(visibleTabs(s, 'decide')).toEqual([])
  })

  test('modos enxutos (ask, investigate, card, kb-review) têm abas e não quebram o painel', async () => {
    for (const id of ['ask-1', 'inv-1', 'card-1', 'kb-review-1']) {
      const s = buildSnapshot({ dir: `C:/x/${id}`, demand: { id, step: 'EXPLORE' }, files: [], texts: {} })
      expect(visibleTabs(s, 'general').map(([tab]) => tab)).toEqual(['general'])
      expect(visibleTabs(s, 'decide')).toEqual([])
      expect(viewFor(s.kind, 'metrics').view).toBe('metrics')
    }
  })

  test('refinamento e entendimento: dúvidas de cada card no painel de dúvidas', async () => {
    const card = (n: number) => ['# Refinamento', '', '## Dúvidas', '', '**Escopo**',
      `- **D1. Pergunta ${n}?** contexto *Para:* PO`, '', '**Respondidas em 01/12**', '- **D2.** sim (PO, 01/12). *Para:* PO',
      '', '## Fontes', 'x'].join('\n')
    const files = ['refine-us-1.md', 'refine-us-2.md', 'refine-ref-sprint-48.md']
    const texts = { 'refine-us-1.md': card(1), 'refine-us-2.md': card(2), 'refine-ref-sprint-48.md': '# Refinamento\n\n## Quem responde\n**PO** — us-1 D1' }
    const s = buildSnapshot({ dir: 'C:/x/ref-sprint-48', demand: { id: 'ref-sprint-48', step: 'ANSWER' }, files, texts })
    expect(s.kind).toBe('refine')
    expect(s.doubts.map(d => d.id)).toEqual(['us-1 D1', 'us-1 D2', 'us-2 D1', 'us-2 D2'])
    expect(s.doubts.filter(d => /respondid/i.test(d.group)).length).toBe(2)
    expect(visibleTabs(s, 'decide').map(([tab]) => tab)).toEqual(['questions'])
    const one = buildSnapshot({ dir: 'C:/x/exp-us-3', demand: { id: 'exp-us-3', step: 'ANSWER' }, files: ['explain-us-3.md'], texts: { 'explain-us-3.md': card(3) } })
    expect(one.kind).toBe('explain')
    expect(one.doubts.map(d => d.id)).toEqual(['D1', 'D2'])
  })

  test('riscos da estimativa: subtópicos, na linha ou a seção antiga', async () => {
    const lines = (...l: string[]) => l.join('\n')
    const lev = lines('- **Confiança:** média.', '- **Riscos:**', '  - **Texto como contrato:** testes.', '  - **UX:** sem desenho.', '', '### Fora')
    expect(parseEstimate(lev).risks).toBe(lines('- **Texto como contrato:** testes.', '- **UX:** sem desenho.'))
    expect(parseEstimate(lines('- **Riscos:** legado sem teste.', '- **Outro:** x')).risks).toBe('legado sem teste.')
    expect(parseEstimate(lines('## 5. Riscos', '- ambiente de QA', '## 6. Fontes')).risks).toBe('- ambiente de QA')
    expect(parseEstimate(lines('## Estimativa', '- **Story points:** 3')).risks).toBe('')
  })

  test('painel v4: o argumento do /panel leva ao painel e à aba', async () => {
    expect(viewFor('development', '')).toEqual({ view: 'general', tab: '' })
    expect(viewFor('development', 'critérios')).toEqual({ view: 'general', tab: '' })
    expect(viewFor('development', 'revisao')).toEqual({ view: 'decide', tab: 'review' })
    expect(viewFor('development', 'roteiro')).toEqual({ view: 'decide', tab: 'manual' })
    expect(viewFor('pr-review', 'achados')).toEqual({ view: 'decide', tab: 'comments' })
    expect(viewFor('survey', 'decisoes')).toEqual({ view: 'decide', tab: '' })
    expect(viewFor('survey', 'agentes')).toEqual({ view: 'metrics', tab: '' })
    expect(viewFor('development', 'diffs')).toEqual({ view: 'general', tab: '' })
    expect(viewFor('survey', 'providers')).toEqual({ view: 'providers', tab: '' })
    expect(viewFor('ask', 'provedores')).toEqual({ view: 'providers', tab: '' })
  })
})

test('tempo que falta para a cota renovar: minutos, horas e dias', () => {
  const now = Date.parse('2026-12-23T13:55:00Z')
  const left = (iso: string) => timeLeft(iso, now)
  expect([
    left('2026-12-23T14:00:00Z'), left('2026-12-23T15:28:00Z'), left('2026-12-24T13:55:00Z'), left('2026-12-28T00:00:00Z'),
    left('2027-01-22T15:54:15Z'), left('2026-12-23T13:00:00Z'), left(''),
  ]).toEqual(['5min', '1h33', '1d', '4d', '30d', '', ''])
})
