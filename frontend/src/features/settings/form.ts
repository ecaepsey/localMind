import type { AssistantConfig, BusinessProfile } from '../../api/types'
import type { MessageKey } from '../../i18n/messages'
import type { Params } from '../../i18n/translate'
import { LIMITS } from './limits'

/** A validation message, translated when rendered. */
export interface FieldError {
  key: MessageKey
  params: Params
}

export type FieldErrors<T> = Partial<Record<keyof T, FieldError>>

/** Assistant form state: list fields are edited as text, one item per line. */
export interface AssistantDraft {
  name: string
  system_prompt: string
  responsibilities: string
  response_rules: string
}

export function linesToList(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
}

export function listToLines(items: string[]): string {
  return items.join('\n')
}

export function toAssistantDraft(config: AssistantConfig): AssistantDraft {
  return {
    name: config.name,
    system_prompt: config.system_prompt,
    responsibilities: listToLines(config.responsibilities),
    response_rules: listToLines(config.response_rules),
  }
}

export function fromAssistantDraft(draft: AssistantDraft): AssistantConfig {
  return {
    name: draft.name.trim(),
    system_prompt: draft.system_prompt.trim(),
    responsibilities: linesToList(draft.responsibilities),
    response_rules: linesToList(draft.response_rules),
  }
}

export function toProfileDraft(profile: BusinessProfile): BusinessProfile {
  return { ...profile }
}

export function fromProfileDraft(draft: BusinessProfile): BusinessProfile {
  return {
    company_name: draft.company_name.trim(),
    industry: draft.industry.trim(),
    description: draft.description.trim(),
    preferred_language: draft.preferred_language.trim(),
  }
}

function tooLong(value: string, max: number): FieldError | undefined {
  const length = value.trim().length
  return length > max ? { key: 'validation.tooLong', params: { length, max } } : undefined
}

function listError(text: string): FieldError | undefined {
  const items = linesToList(text)
  if (items.length > LIMITS.listItems) {
    return { key: 'validation.tooManyLines', params: { count: items.length, max: LIMITS.listItems } }
  }
  const index = items.findIndex((item) => item.length > LIMITS.listItem)
  if (index !== -1) {
    return { key: 'validation.lineTooLong', params: { line: index + 1, max: LIMITS.listItem } }
  }
  return undefined
}

function compact<T>(errors: FieldErrors<T>): FieldErrors<T> {
  return Object.fromEntries(Object.entries(errors).filter(([, v]) => v !== undefined)) as FieldErrors<T>
}

export function validateProfile(draft: BusinessProfile): FieldErrors<BusinessProfile> {
  return compact({
    company_name: tooLong(draft.company_name, LIMITS.companyName),
    industry: tooLong(draft.industry, LIMITS.industry),
    description: tooLong(draft.description, LIMITS.description),
    preferred_language: tooLong(draft.preferred_language, LIMITS.preferredLanguage),
  })
}

export function validateAssistant(draft: AssistantDraft): FieldErrors<AssistantDraft> {
  return compact({
    name: tooLong(draft.name, LIMITS.assistantName),
    system_prompt: tooLong(draft.system_prompt, LIMITS.systemPrompt),
    responsibilities: listError(draft.responsibilities),
    response_rules: listError(draft.response_rules),
  })
}
