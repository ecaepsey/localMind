import { useEffect, useRef } from 'react'
import { useI18n } from '../../i18n/context'
import { Composer } from './Composer'
import { MessageItem } from './MessageItem'
import type { UiMessage } from './state'

interface Props {
  messages: UiMessage[]
  streaming: boolean
  onSend: (text: string) => void
  onStop: () => void
  onRetry: () => void
}

export function ChatView({ messages, streaming, onSend, onStop, onRetry }: Props) {
  const { t } = useI18n()
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: 'end' })
  }, [messages])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-3xl flex-col gap-6 px-4 py-6">
          {messages.length === 0 ? (
            <div className="mt-24 text-center text-slate-500 dark:text-slate-400">
              <h2 className="text-xl font-semibold text-slate-800 dark:text-slate-100">
                {t('chat.emptyTitle')}
              </h2>
              <p className="mt-2 text-sm">{t('chat.emptySubtitle')}</p>
            </div>
          ) : (
            messages.map((m, i) => (
              <MessageItem
                key={m.id}
                message={m}
                isLast={i === messages.length - 1}
                onRetry={onRetry}
              />
            ))
          )}
          <div ref={bottomRef} />
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4">
        <Composer streaming={streaming} onSend={onSend} onStop={onStop} />
      </div>
    </div>
  )
}
