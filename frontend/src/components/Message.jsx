import { ShoppingBasket } from 'lucide-react'
import { formatTime } from '../format.js'
import { ResponseCard } from './Cards.jsx'

export function AgentAvatar() {
  return (
    <span className="avatar" aria-hidden="true">
      <ShoppingBasket size={16} />
    </span>
  )
}

export function Message({ message, onReply }) {
  const mine = message.role === 'user'
  return (
    <div className={`message ${mine ? 'from-customer' : 'from-agent'}`}>
      {!mine && <AgentAvatar />}
      <div className="message-body">
        <div className="bubble">{message.content}</div>
        {!mine && message.cards?.length > 0 && (
          <div className="cards">
            {message.cards.map((card, i) => (
              <ResponseCard key={`${card.type}-${i}`} card={card} onReply={onReply} />
            ))}
          </div>
        )}
        <time className="stamp" dateTime={new Date(message.at).toISOString()}>
          {mine ? 'You' : 'Basket Lane'} · {formatTime(message.at)}
        </time>
      </div>
    </div>
  )
}

export function TypingIndicator() {
  return (
    <div className="message from-agent" role="status" aria-label="Support is typing">
      <AgentAvatar />
      <div className="message-body">
        <div className="bubble typing">
          <span />
          <span />
          <span />
        </div>
      </div>
    </div>
  )
}
