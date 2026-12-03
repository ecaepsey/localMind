let counter = 0

// crypto.randomUUID() is only available in secure contexts, which plain-HTTP LAN access is not.
// Letters, digits and "-" only (the chat API accepts [A-Za-z0-9_-]).
export function newId(): string {
  counter += 1
  const random = Math.floor(Math.random() * 2 ** 32).toString(36)
  return `${Date.now().toString(36)}-${counter.toString(36)}-${random}`
}
