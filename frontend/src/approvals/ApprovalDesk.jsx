// The staff approval desk at /approvals: a person signed in with the approver passcode approves or rejects refunds
// that customers asked for in the support chat. Separate from the customer chat; nothing links to it from there.
//
// The passcode is typed here and kept only in this page's memory (never in storage, the URL or the build), and is
// sent with each request in the X-Approver-Code header. The server checks it, limits wrong attempts, and refuses
// any refund that nobody decides in time.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, Lock, LogOut, ShieldCheck, X } from 'lucide-react'
import { formatMoney } from '../format.js'
import './approvals.css'

const POLL_MS = 3000
const HEADER = 'X-Approver-Code'

async function call(path, code, options = {}) {
  let response
  try {
    response = await fetch(path, {
      ...options,
      headers: { Accept: 'application/json', [HEADER]: code, ...(options.headers || {}) },
      cache: 'no-store',
    })
  } catch {
    return { status: 0, data: null }
  }
  let data = null
  try {
    data = await response.json()
  } catch {
    data = null
  }
  return { status: response.status, data }
}

const REFUSALS = {
  0: "Couldn't reach the server. Check your connection and try again.",
  401: 'Wrong passcode.',
  404: 'The approval desk is not enabled on this server.',
  429: 'Too many wrong passcodes. Try again in a few minutes.',
}

export default function ApprovalDesk() {
  const code = useRef('')
  const [unlocked, setUnlocked] = useState(false)
  const [draft, setDraft] = useState('')
  const [error, setError] = useState('')
  const [checking, setChecking] = useState(false)
  const [pending, setPending] = useState([])
  const [busyId, setBusyId] = useState(null)
  const [notice, setNotice] = useState(null)
  const [now, setNow] = useState(() => Date.now())
  const loadedAt = useRef(Date.now())

  const lock = useCallback((message = '') => {
    code.current = ''
    setUnlocked(false)
    setPending([])
    setNotice(null)
    setError(message)
  }, [])

  const refresh = useCallback(async () => {
    const { status, data } = await call('/api/approvals', code.current)
    if (status === 200 && Array.isArray(data?.pending)) {
      loadedAt.current = Date.now()
      setPending(data.pending)
      return true
    }
    if (status === 401 || status === 429 || status === 404) lock(REFUSALS[status])
    return false
  }, [lock])

  async function signIn(event) {
    event.preventDefault()
    if (!draft || checking) return
    setChecking(true)
    setError('')
    code.current = draft
    const { status, data } = await call('/api/approvals', draft)
    setChecking(false)
    setDraft('')
    if (status === 200) {
      loadedAt.current = Date.now()
      setPending(Array.isArray(data?.pending) ? data.pending : [])
      setUnlocked(true)
    } else {
      code.current = ''
      setError(REFUSALS[status] || 'Something went wrong. Please try again.')
    }
  }

  async function decide(item, decision) {
    setBusyId(item.id)
    const { status, data } = await call(`/api/approvals/${encodeURIComponent(item.id)}`, code.current, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision }),
    })
    setBusyId(null)
    const amount = formatMoney(item.amount, 'INR')
    if (status === 200) {
      setNotice({
        tone: data?.status === 'approved' ? 'ok' : 'neutral',
        text:
          data?.status === 'approved'
            ? `Approval recorded for ${amount} on ${item.order_id}. This is not yet a refund: it is processed separately, and the customer's chat shows whether it went through.`
            : `Rejected ${amount} for ${item.order_id}. No money has moved.`,
      })
    } else if (status === 409 || status === 404) {
      setNotice({ tone: 'warn', text: `${item.order_id}: this request was already decided or has expired.` })
    } else if (status === 401 || status === 429) {
      lock(REFUSALS[status])
      return
    } else {
      setNotice({ tone: 'warn', text: REFUSALS[status] || 'That decision could not be saved. Please try again.' })
    }
    refresh()
  }

  useEffect(() => {
    if (!unlocked) return undefined
    const poll = setInterval(refresh, POLL_MS)
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => {
      clearInterval(poll)
      clearInterval(tick)
    }
  }, [unlocked, refresh])

  return (
    <div className="desk">
      <header className="desk-header">
        <div className="desk-brand">
          <span className="desk-badge" aria-hidden="true">
            <ShieldCheck size={20} />
          </span>
          <div>
            <h1>Staff approval desk</h1>
            <p>Basket Lane · refunds waiting for a person</p>
          </div>
        </div>
        {unlocked && (
          <button type="button" className="desk-button ghost" onClick={() => lock()}>
            <LogOut size={16} /> Lock desk
          </button>
        )}
      </header>

      <p className="desk-staff-only" role="note">
        For store staff only. Customers: the support chat is at <a href="/">the Basket Lane home page</a>.
      </p>

      {!unlocked ? (
        <form className="desk-card desk-signin" onSubmit={signIn}>
          <h2>
            <Lock size={18} /> Sign in
          </h2>
          <p className="desk-muted">Enter the approver passcode to review refund requests.</p>
          <label htmlFor="approver-code">Approver passcode</label>
          <input
            id="approver-code"
            type="password"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            autoComplete="off"
            spellCheck="false"
            autoFocus
          />
          {error && (
            <p className="desk-error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="desk-button primary" disabled={!draft || checking}>
            {checking ? 'Checking…' : 'Open the desk'}
          </button>
        </form>
      ) : (
        <main className="desk-main">
          {notice && (
            <p className={`desk-notice ${notice.tone}`} role="status">
              {notice.text}
            </p>
          )}
          <h2 className="desk-count">
            {pending.length === 0
              ? 'No refunds waiting'
              : `${pending.length} refund${pending.length === 1 ? '' : 's'} waiting for a decision`}
          </h2>
          {pending.length === 0 && (
            <p className="desk-muted">
              Ask for a refund in the support chat (in another tab). It appears here while the customer waits. If no one
              decides in time, it is refused automatically.
            </p>
          )}
          <ul className="desk-list">
            {pending.map((item) => {
              const left = Math.max(0, item.seconds_left - Math.floor((now - loadedAt.current) / 1000))
              return (
                <li key={item.id} className="desk-card desk-item">
                  <div className="desk-item-top">
                    <div>
                      <p className="desk-order">{item.order_id}</p>
                      <p className="desk-amount">{formatMoney(item.amount, 'INR')}</p>
                    </div>
                    <span className={`desk-timer ${left <= 20 ? 'urgent' : ''}`}>{left}s left</span>
                  </div>
                  <dl className="desk-facts">
                    <dt>Customer</dt>
                    <dd>{item.customer}</dd>
                    <dt>Policy check</dt>
                    <dd>{item.reason}</dd>
                    <dt>Request</dt>
                    <dd className="desk-id">{item.id}</dd>
                  </dl>
                  <div className="desk-actions">
                    <button
                      type="button"
                      className="desk-button primary"
                      disabled={busyId !== null || left === 0}
                      onClick={() => decide(item, 'approve')}
                    >
                      <Check size={16} /> Approve refund
                    </button>
                    <button
                      type="button"
                      className="desk-button danger"
                      disabled={busyId !== null || left === 0}
                      onClick={() => decide(item, 'reject')}
                    >
                      <X size={16} /> Reject
                    </button>
                  </div>
                </li>
              )
            })}
          </ul>
        </main>
      )}
    </div>
  )
}
