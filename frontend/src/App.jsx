import { useCallback, useEffect, useRef, useState } from 'react'
import { CircleExclamationPoint, MessageCircle, RotateCw, ShieldCheck, Sparkles, SquarePen } from 'lucide-react'
import { MAX_MESSAGES, checkHealth, sendChat } from './api.js'
import { Composer } from './components/Composer.jsx'
import { Header } from './components/Header.jsx'
import { Message, TypingIndicator } from './components/Message.jsx'
import { QuickActions } from './components/QuickActions.jsx'

const EXAMPLES = [
  'Where is my order BL-',
  'Mera order kab aayega? Order id BL-',
  'My parcel arrived damaged. Please refund order BL-',
  "I'd like to talk to a person, please.",
]
const HEALTH_EVERY_MS = 30_000

export default function App() {
  const [messages, setMessages] = useState([]) // {id, role, content, at, cards?}
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [health, setHealth] = useState('checking')

  const pending = useRef(false) // blocks a second send before React re-renders
  const session = useRef(0) // replies that arrive after "New chat" are dropped
  const nextId = useRef(1)
  const scroller = useRef(null)
  const input = useRef(null)

  const refreshHealth = useCallback(async () => {
    setHealth((await checkHealth()) ? 'online' : 'offline')
  }, [])

  useEffect(() => {
    refreshHealth()
    const timer = setInterval(refreshHealth, HEALTH_EVERY_MS)
    return () => clearInterval(timer)
  }, [refreshHealth])

  useEffect(() => {
    const el = scroller.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [messages, busy, error])

  const request = useCallback(
    async (history) => {
      if (pending.current) return
      pending.current = true
      const mySession = session.current
      setBusy(true)
      setError(null)
      try {
        const { reply, cards } = await sendChat(history)
        if (session.current !== mySession) return
        setMessages((current) => [
          ...current,
          { id: nextId.current++, role: 'assistant', content: reply, cards, at: Date.now() },
        ])
        setHealth('online')
      } catch (e) {
        if (session.current !== mySession) return
        setError(e.message || 'Something went wrong. Please try again.')
        refreshHealth()
      } finally {
        if (session.current === mySession) {
          pending.current = false
          setBusy(false)
        }
      }
    },
    [refreshHealth],
  )

  const send = useCallback(
    (text) => {
      const content = text.trim()
      if (!content || pending.current || messages.length >= MAX_MESSAGES) return
      const history = [...messages, { id: nextId.current++, role: 'user', content, at: Date.now() }]
      setMessages(history)
      setDraft('')
      request(history)
    },
    [messages, request],
  )

  const retry = () => {
    if (messages.at(-1)?.role === 'user') request(messages)
  }

  const startDraft = (text) => {
    setDraft(text)
    requestAnimationFrame(() => {
      const el = input.current
      if (!el) return
      el.focus()
      el.setSelectionRange(text.length, text.length)
    })
  }

  const newChat = () => {
    session.current += 1
    pending.current = false
    setBusy(false)
    setError(null)
    setMessages([])
    setDraft('')
    input.current?.focus()
  }

  const started = messages.length > 0
  const locked = messages.length >= MAX_MESSAGES

  return (
    <div className="app">
      <Header status={health} />
      <main className={`layout ${started ? 'started' : ''}`}>
        <aside className="intro">
          <p className="eyebrow">Customer support</p>
          <h1>How can we help you today?</h1>
          <p className="lead">Track a delivery, ask about a refund or reach our team, all in one chat.</p>
          <QuickActions onPick={startDraft} disabled={locked} />
          <p className="safety">
            <ShieldCheck size={16} aria-hidden="true" />
            Never share passwords or card details in chat.
          </p>
        </aside>

        <section className="chat" aria-label="Support chat">
          <div className="chat-head">
            <div className="chat-title">
              <MessageCircle size={18} aria-hidden="true" />
              <span>Chat with Basket Lane</span>
            </div>
            {started && (
              <button type="button" className="ghost-button" onClick={newChat}>
                <SquarePen size={15} aria-hidden="true" />
                New chat
              </button>
            )}
          </div>

          <div className="chat-scroll" ref={scroller}>
            {!started ? (
              <div className="empty">
                <span className="empty-icon" aria-hidden="true">
                  <Sparkles size={22} />
                </span>
                <h2>Start a conversation</h2>
                <p>Tell us what you need, with your order id if you have it. Try one of these:</p>
                <div className="examples">
                  {EXAMPLES.map((text) => (
                    <button key={text} type="button" className="example" onClick={() => startDraft(text)}>
                      {text.endsWith('BL-') ? `${text}…` : text}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="messages" aria-live="polite">
                {messages.map((m, i) => (
                  <Message
                    key={m.id}
                    message={m}
                    onReply={i === messages.length - 1 && !busy && !locked ? send : undefined}
                  />
                ))}
                {busy && <TypingIndicator />}
                {error && (
                  <div className="notice notice-error" role="alert">
                    <CircleExclamationPoint size={18} aria-hidden="true" />
                    <span>{error}</span>
                    <button type="button" className="notice-action" onClick={retry} disabled={busy}>
                      <RotateCw size={14} aria-hidden="true" />
                      Try again
                    </button>
                  </div>
                )}
                {locked && !busy && (
                  <div className="notice">
                    <span>This chat has reached its length limit. Start a new chat to continue.</span>
                    <button type="button" className="notice-action" onClick={newChat}>
                      <SquarePen size={14} aria-hidden="true" />
                      New chat
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          <Composer ref={input} value={draft} onChange={setDraft} onSend={send} busy={busy} locked={locked} />
        </section>
      </main>
    </div>
  )
}
