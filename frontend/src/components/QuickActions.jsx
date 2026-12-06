import { ArrowRight, Headset, PackageSearch, ReceiptText } from 'lucide-react'

// A quick action only starts a message: the customer adds the order id and sends it.
export const QUICK_ACTIONS = [
  {
    id: 'track',
    icon: PackageSearch,
    title: 'Track an order',
    text: 'See where your package is and when it arrives.',
    draft: 'Where is my order BL-',
  },
  {
    id: 'refund',
    icon: ReceiptText,
    title: 'Request a refund',
    text: 'Ask for money back on a delivered order.',
    draft: "I'd like a refund for my order BL-",
  },
  {
    id: 'human',
    icon: Headset,
    title: 'Talk to support',
    text: 'Reach a person on our support team.',
    draft: "I'd like to talk to a person, please.",
  },
]

export function QuickActions({ onPick, disabled }) {
  return (
    <div className="quick-actions">
      {QUICK_ACTIONS.map(({ id, icon: Icon, title, text, draft }) => (
        <button key={id} type="button" className="quick-action" onClick={() => onPick(draft)} disabled={disabled}>
          <span className="quick-icon" aria-hidden="true">
            <Icon size={20} />
          </span>
          <span className="quick-text">
            <strong>{title}</strong>
            <span>{text}</span>
          </span>
          <ArrowRight className="quick-arrow" size={16} aria-hidden="true" />
        </button>
      ))}
    </div>
  )
}
