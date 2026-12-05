import type { SetupStatus, SetupStep } from '../../api/types'
import type { Translate } from '../../i18n/translate'

export const SETUP_PATH = '/setup'

export const STEP_ORDER: SetupStep[] = [
  'welcome',
  'hardware',
  'model',
  'download',
  'business',
  'assistant',
  'documents',
  'ready',
]

const SIZES: Record<string, 'small' | 'balanced' | 'large'> = {
  'qwen3:0.6b': 'small',
  'qwen3:1.7b': 'balanced',
  'qwen3:4b': 'large',
}

/** A plain-language name for a chat model, with its technical name. */
export function modelLabel(name: string, t: Translate): string {
  const size = SIZES[name]
  return size ? `${t(`setup.model.${size}`)} (${name})` : name
}

/** What the AI runtime is doing, in plain words. */
export function runtimeText(status: SetupStatus, t: Translate): string {
  const r = status.runtime
  if (r.reachable && !r.private) return t('setup.runtime.existing', { version: r.version ?? '' })
  switch (r.state) {
    case 'running':
      return t('setup.runtime.running')
    case 'downloading':
      return t('setup.runtime.downloading')
    case 'installing':
      return t('setup.runtime.installing')
    case 'starting':
    case 'stopped':
      return t('setup.runtime.starting')
    case 'unsupported':
      return t('setup.runtime.unsupported')
    case 'failed':
      return t('setup.runtime.failed')
    case 'not_installed':
      return t('setup.runtime.notInstalled')
    default:
      return r.reachable ? t('setup.runtime.running') : t('setup.runtime.notRunning')
  }
}
