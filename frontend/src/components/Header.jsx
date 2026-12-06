import { ShoppingBasket } from 'lucide-react'

const STATUS = {
  checking: { label: 'Connecting…', tone: 'muted' },
  online: { label: 'Support online', tone: 'success' },
  offline: { label: 'Support offline', tone: 'danger' },
}

export function Header({ status }) {
  const { label, tone } = STATUS[status] || STATUS.checking
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <a className="brand" href="/" aria-label="Basket Lane Support home">
          <span className="brand-mark" aria-hidden="true">
            <ShoppingBasket size={18} strokeWidth={2.2} />
          </span>
          <span className="brand-name">Basket Lane</span>
          <span className="brand-divider" aria-hidden="true" />
          <span className="brand-product">Support</span>
        </a>
        <span className={`status status-${tone}`} role="status" aria-label={label} title={label}>
          <span className="status-dot" aria-hidden="true" />
          <span className="status-text">{label}</span>
        </span>
      </div>
    </header>
  )
}
