// Keep in sync with backend/src/localmind/modules/assistant/schemas.py.
export const LIMITS = {
  companyName: 200,
  industry: 200,
  description: 2000,
  preferredLanguage: 50,
  assistantName: 100,
  systemPrompt: 4000,
  listItems: 20,
  listItem: 300,
} as const
