import { useState } from 'react'
import { Check, ChevronDown, ChevronUp, CircleCheck, CircleHelp, CircleX, Headset, Package, Truck } from 'lucide-react'
import { formatDate, formatMoney, statusLabel } from '../format.js'

// Each card shows only the fields the server sent for it.

const STEPS = ['placed', 'shipped', 'out_for_delivery', 'delivered']

// onReply(text) sends a customer message; it is only given to the latest reply, while nothing is being sent.
export function ResponseCard({ card, onReply }) {
  if (card.type === 'tracking') return <TrackingCard card={card} />
  if (card.type === 'refund') return <RefundCard card={card} />
  if (card.type === 'refund_confirm') return <RefundConfirmCard card={card} onReply={onReply} />
  if (card.type === 'handoff') return <HandoffCard card={card} />
  return null
}

function TrackingCard({ card }) {
  const [showAll, setShowAll] = useState(false)
  const step = STEPS.indexOf(card.status)
  const cancelled = card.status === 'cancelled'
  const events = Array.isArray(card.events) ? card.events : []
  const visible = showAll ? events : events.slice(-3)
  const tone = cancelled ? 'muted' : card.status === 'delivered' ? 'success' : 'info'

  return (
    <section className="card" aria-label={`Tracking for order ${card.order_id}`}>
      <header className="card-head">
        <span className={`card-icon tone-${tone}`}>
          {card.status === 'delivered' ? <Package size={18} /> : <Truck size={18} />}
        </span>
        <div className="card-title">
          <span className="card-kicker">Order {card.order_id}</span>
          <strong>{statusLabel(card.status)}</strong>
        </div>
      </header>

      {!cancelled && step >= 0 && (
        <ol className="progress" aria-label="Delivery progress">
          {STEPS.map((name, i) => (
            <li key={name} className={i < step ? 'done' : i === step ? 'current' : ''}>
              <span className="dot">{i <= step && <Check size={11} strokeWidth={3} />}</span>
              <span className="progress-label">{statusLabel(name)}</span>
            </li>
          ))}
        </ol>
      )}

      {(card.courier || card.eta || card.delivered_date) && (
        <dl className="facts">
          {card.courier && (
            <div>
              <dt>Courier</dt>
              <dd>{card.courier}</dd>
            </div>
          )}
          {card.delivered_date ? (
            <div>
              <dt>Delivered on</dt>
              <dd>{formatDate(card.delivered_date)}</dd>
            </div>
          ) : (
            card.eta && (
              <div>
                <dt>Expected by</dt>
                <dd>{formatDate(card.eta)}</dd>
              </div>
            )
          )}
        </dl>
      )}

      {events.length > 0 && (
        <div className="timeline">
          <ul>
            {[...visible].reverse().map((e, i) => (
              <li key={`${e.date}-${e.event}-${i}`} className={i === 0 ? 'latest' : ''}>
                <span className="timeline-event">{e.event}</span>
                {e.date && <span className="timeline-date">{formatDate(e.date)}</span>}
              </li>
            ))}
          </ul>
          {events.length > 3 && (
            <button type="button" className="link-button" onClick={() => setShowAll((v) => !v)}>
              {showAll ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              {showAll ? 'Show less' : `Show all ${events.length} updates`}
            </button>
          )}
        </div>
      )}
    </section>
  )
}

const REFUND_LOOK = {
  processed: { title: 'Refund processed', tone: 'success', amount: 'amount', card: 'card-success' },
  already_refunded: { title: 'Already refunded', tone: 'info', amount: 'amount amount-plain', card: '' },
  not_approved: { title: 'Refund not approved', tone: 'warning', amount: 'amount amount-muted', card: '' },
}

function RefundCard({ card }) {
  const look = REFUND_LOOK[card.status] || REFUND_LOOK.not_approved
  return (
    <section className={`card ${look.card}`} aria-label={`Refund for order ${card.order_id}`}>
      <header className="card-head">
        <span className={`card-icon tone-${look.tone}`}>
          {card.status === 'not_approved' ? <CircleX size={18} /> : <CircleCheck size={18} />}
        </span>
        <div className="card-title">
          <span className="card-kicker">Order {card.order_id}</span>
          <strong>{look.title}</strong>
        </div>
      </header>
      <div className="amount-row">
        <span className={look.amount}>{formatMoney(card.amount, card.currency)}</span>
        {card.reference && <span className="reference">Ref. {card.reference}</span>}
      </div>
      {card.status === 'processed' && typeof card.order_total === 'number' && (
        <dl className="facts facts-3">
          <div>
            <dt>Order total</dt>
            <dd>{money(card.order_total)}</dd>
          </div>
          <div>
            <dt>Refunded so far</dt>
            <dd>{money(card.refunded_total)}</dd>
          </div>
          <div>
            <dt>Left to refund</dt>
            <dd>{money(card.remaining)}</dd>
          </div>
        </dl>
      )}
    </section>
  )

  function money(value) {
    return formatMoney(value, card.currency)
  }
}

// The agent's question "partial or full?" with the numbers it is about. Each button sends a plain customer message,
// worded so the agent reads it the same way as if the customer had typed it; nothing is decided in the page.
function RefundConfirmCard({ card, onReply }) {
  const money = (value) => formatMoney(value, card.currency)
  const remainingKind = card.kind === 'remaining'
  const choices = remainingKind
    ? [
        { label: `Refund the remaining ${money(card.remaining)}`, text: `Yes, please refund the remaining ${money(card.remaining)}.`, primary: true },
        { label: 'No, thanks', text: 'No, thanks.' },
      ]
    : [
        { label: `Partial refund: ${money(card.proposed)}`, text: `Partial refund of ${money(card.proposed)} only, please.`, primary: true },
        { label: `Full refund: ${money(card.order_total)}`, text: `Full refund of ${money(card.order_total)}, please.` },
        { label: 'No refund', text: 'No, thanks.', quiet: true },
      ]

  return (
    <section className="card card-confirm" aria-label={`Confirm the refund for order ${card.order_id}`}>
      <header className="card-head">
        <span className="card-icon tone-info">
          <CircleHelp size={18} />
        </span>
        <div className="card-title">
          <span className="card-kicker">Order {card.order_id}</span>
          <strong>{remainingKind ? 'Refund the rest of this order?' : 'Partial or full refund?'}</strong>
        </div>
        <span className="pill tone-info">Needs your answer</span>
      </header>

      <dl className="facts facts-3">
        <div>
          <dt>Order total</dt>
          <dd>{money(card.order_total)}</dd>
        </div>
        {remainingKind ? (
          <>
            <div>
              <dt>Already refunded</dt>
              <dd>{money(card.refunded)}</dd>
            </div>
            <div>
              <dt>Left to refund</dt>
              <dd>{money(card.remaining)}</dd>
            </div>
          </>
        ) : (
          <div>
            <dt>You asked for</dt>
            <dd>
              {money(card.proposed)} <span className="tag">partial</span>
            </dd>
          </div>
        )}
      </dl>

      {onReply && (
        <div className="choices">
          {choices.map((c) => (
            <button
              key={c.label}
              type="button"
              className={`choice ${c.primary ? 'choice-primary' : ''} ${c.quiet ? 'choice-quiet' : ''}`}
              onClick={() => onReply(c.text)}
            >
              {c.label}
            </button>
          ))}
        </div>
      )}
    </section>
  )
}

function HandoffCard({ card }) {
  return (
    <section className="card" aria-label="Passed to our support team">
      <header className="card-head">
        <span className="card-icon tone-info">
          <Headset size={18} />
        </span>
        <div className="card-title">
          <span className="card-kicker">Support team</span>
          <strong>A person will follow up</strong>
        </div>
        {card.ticket && <span className="pill tone-info">Ticket {card.ticket}</span>}
      </header>
    </section>
  )
}
