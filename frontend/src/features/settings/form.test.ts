import { describe, expect, it } from 'vitest'
import {
  fromAssistantDraft,
  fromProfileDraft,
  linesToList,
  toAssistantDraft,
  validateAssistant,
  validateProfile,
} from './form'
import { LIMITS } from './limits'

const PROFILE = { company_name: 'Acme', industry: 'Retail', description: 'Shop', preferred_language: '' }
const DRAFT = { name: 'Aida', system_prompt: '', responsibilities: '', response_rules: '' }

describe('list fields', () => {
  it('splits lines, trims them and drops blank ones', () => {
    expect(linesToList('  a \n\n b\r\n   \nc')).toEqual(['a', 'b', 'c'])
  })

  it('round-trips assistant config through the draft', () => {
    const config = { name: 'Aida', system_prompt: 'Be warm.', responsibilities: ['A', 'B'], response_rules: ['R'] }
    expect(fromAssistantDraft(toAssistantDraft(config))).toEqual(config)
  })

  it('trims values before saving', () => {
    expect(fromProfileDraft({ ...PROFILE, company_name: '  Acme  ' }).company_name).toBe('Acme')
    expect(fromAssistantDraft({ ...DRAFT, name: ' Aida ', response_rules: ' x \n' })).toMatchObject({
      name: 'Aida',
      response_rules: ['x'],
    })
  })
})

describe('validation', () => {
  it('accepts valid values and counts length after trimming', () => {
    expect(validateProfile(PROFILE)).toEqual({})
    expect(validateProfile({ ...PROFILE, company_name: `  ${'x'.repeat(LIMITS.companyName)}  ` })).toEqual({})
  })

  it('reports fields over their limit', () => {
    const errors = validateProfile({ ...PROFILE, description: 'x'.repeat(LIMITS.description + 1) })
    expect(Object.keys(errors)).toEqual(['description'])
    expect(errors.description).toEqual({
      key: 'validation.tooLong',
      params: { length: LIMITS.description + 1, max: LIMITS.description },
    })
  })

  it('limits the number and length of list lines', () => {
    const many = Array.from({ length: LIMITS.listItems + 1 }, (_, i) => `rule ${i}`).join('\n')
    expect(validateAssistant({ ...DRAFT, response_rules: many }).response_rules?.key).toBe('validation.tooManyLines')
    const long = `ok\n${'x'.repeat(LIMITS.listItem + 1)}`
    expect(validateAssistant({ ...DRAFT, responsibilities: long }).responsibilities).toEqual({
      key: 'validation.lineTooLong',
      params: { line: 2, max: LIMITS.listItem },
    })
    expect(validateAssistant(DRAFT)).toEqual({})
  })
})
