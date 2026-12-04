import { useCallback, useState } from 'react'
import { ConfirmDialog, type ConfirmOptions } from './ui'

export type { ConfirmOptions }

/**
 * An in-app confirmation dialog (browser confirm() blocks the page and cannot be styled).
 * `confirm(options)` resolves to true when the user confirms.
 */
export function useConfirm() {
  const [request, setRequest] = useState<(ConfirmOptions & { resolve: (ok: boolean) => void }) | null>(null)
  const confirm = useCallback(
    (options: ConfirmOptions) => new Promise<boolean>((resolve) => setRequest({ ...options, resolve })),
    [],
  )
  const close = (ok: boolean) => {
    request?.resolve(ok)
    setRequest(null)
  }
  const dialog = request ? <ConfirmDialog options={request} onClose={close} /> : null
  return { confirm, dialog }
}
