// The only two calls the page makes. Everything shown in the chat comes from these responses.

export const MAX_CHARS = 2000 // same limits as api/main.py
export const MAX_MESSAGES = 40
const TIMEOUT_MS = 180_000 // a refund can wait on a person approving it

const CARD_TYPES = new Set(['tracking', 'refund', 'refund_confirm', 'handoff'])

export class ChatError extends Error {}

/** Send the whole conversation ([{role, content}], oldest first). Returns {reply, cards}. */
export async function sendChat(messages) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS)
  let response
  try {
    response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: messages.map(({ role, content }) => ({ role, content })) }),
      signal: controller.signal,
    })
  } catch {
    throw new ChatError(
      controller.signal.aborted
        ? 'This is taking longer than expected. Please try again in a moment.'
        : "We couldn't reach Basket Lane Support. Please check your connection and try again.",
    )
  } finally {
    clearTimeout(timer)
  }

  let data = null
  try {
    data = await response.json()
  } catch {
    data = null
  }
  if (!response.ok) {
    const detail = (response.status === 422 || response.status === 500) && typeof data?.detail === 'string'
    throw new ChatError(detail ? data.detail : 'Support is unavailable right now. Please try again in a moment.')
  }
  if (!data || typeof data.reply !== 'string' || !data.reply.trim()) {
    throw new ChatError('We received an unexpected response. Please try again.')
  }
  const cards = Array.isArray(data.cards) ? data.cards.filter((c) => c && CARD_TYPES.has(c.type)) : []
  return { reply: data.reply, cards }
}

/** true when the support service answers. */
export async function checkHealth() {
  try {
    const response = await fetch('/api/health', { cache: 'no-store' })
    return response.ok
  } catch {
    return false
  }
}
