import { en, ru, type MessageKey } from './messages'

export type Locale = 'ru' | 'en'
export const LOCALES: Locale[] = ['ru', 'en']
export const DEFAULT_LOCALE: Locale = 'ru'

export type Params = Record<string, string | number>
export type Translate = (key: MessageKey, params?: Params) => string

const MESSAGES: Record<Locale, Record<MessageKey, string>> = { en, ru }

export function translate(locale: Locale, key: MessageKey, params: Params = {}): string {
  return MESSAGES[locale][key].replace(/\{(\w+)\}/g, (match, name: string) =>
    name in params ? String(params[name]) : match,
  )
}

export function isLocale(value: unknown): value is Locale {
  return value === 'ru' || value === 'en'
}

/**
 * Text for an API error. English shows the server's message, which can be more specific (model
 * name, token counts); other locales translate the stable error code and fall back to the
 * server's message for codes they don't know.
 */
export function errorText(locale: Locale, code: string, serverMessage: string): string {
  if (locale === 'en' && serverMessage) return serverMessage
  const key = `error.${code}`
  return key in en ? translate(locale, key as MessageKey) : serverMessage || translate(locale, 'error.unexpected')
}
