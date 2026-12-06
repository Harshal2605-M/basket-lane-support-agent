import { forwardRef, useLayoutEffect, useRef } from 'react'
import { SendHorizontal } from 'lucide-react'
import { MAX_CHARS } from '../api.js'

export const Composer = forwardRef(function Composer({ value, onChange, onSend, busy, locked }, outerRef) {
  const innerRef = useRef(null)
  const ref = outerRef || innerRef
  const canSend = !busy && !locked && value.trim().length > 0

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
    el.style.overflowY = el.scrollHeight > 160 ? 'auto' : 'hidden'
  }, [value, ref])

  function submit(event) {
    event.preventDefault()
    if (canSend) onSend(value)
  }

  function onKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) submit(event)
  }

  const near = value.length > MAX_CHARS * 0.85
  return (
    <form className="composer" onSubmit={submit}>
      <label htmlFor="message" className="visually-hidden">
        Your message
      </label>
      <textarea
        id="message"
        ref={ref}
        rows={1}
        value={value}
        maxLength={MAX_CHARS}
        disabled={locked}
        placeholder={locked ? 'Start a new chat to keep going' : 'Type your message…'}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
      />
      {near && (
        <span className="char-count" aria-live="polite">
          {value.length}/{MAX_CHARS}
        </span>
      )}
      <button type="submit" className="send" disabled={!canSend} aria-label="Send message">
        <SendHorizontal size={18} />
      </button>
    </form>
  )
})
