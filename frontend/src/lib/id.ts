let counter = 0

// crypto.randomUUID() is only available in secure contexts, which plain-HTTP LAN access is not.
export function newId(): string {
  counter += 1
  return `${Date.now().toString(36)}-${counter.toString(36)}`
}
