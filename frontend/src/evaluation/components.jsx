import { AlertTriangle, CheckCircle2, CircleSlash, Clock, FileWarning, Terminal, XCircle } from 'lucide-react'
import { REGENERATE_ALL, REPORT_COMMANDS, REPORT_LABELS, formatAge, formatDateTime } from './data.js'

export function Panel({ title, subtitle, actions, children, className = '' }) {
  return (
    <section className={`ev-panel ${className}`}>
      {(title || actions) && (
        <header className="ev-panel-head">
          <div>
            {title && <h2 className="ev-panel-title">{title}</h2>}
            {subtitle && <p className="ev-panel-sub">{subtitle}</p>}
          </div>
          {actions && <div className="ev-panel-actions">{actions}</div>}
        </header>
      )}
      <div className="ev-panel-body">{children}</div>
    </section>
  )
}

export function MetricCard({ label, value, detail, tone = 'neutral', icon: Icon }) {
  return (
    <div className={`ev-metric ev-tone-${tone}`}>
      <div className="ev-metric-top">
        <span className="ev-metric-label">{label}</span>
        {Icon && (
          <span className="ev-metric-icon" aria-hidden="true">
            <Icon size={16} strokeWidth={2.2} />
          </span>
        )}
      </div>
      <div className="ev-metric-value">{value}</div>
      {detail && <div className="ev-metric-detail">{detail}</div>}
    </div>
  )
}

const PILL_ICONS = { pass: CheckCircle2, fail: XCircle, warn: AlertTriangle, muted: CircleSlash, info: Clock }

export function Pill({ tone = 'muted', children, icon = true }) {
  const Icon = PILL_ICONS[tone]
  return (
    <span className={`ev-pill ev-pill-${tone}`}>
      {icon && Icon && <Icon size={13} strokeWidth={2.4} aria-hidden="true" />}
      {children}
    </span>
  )
}

export function StatusPill({ status }) {
  if (status === 'pass') return <Pill tone="pass">Pass</Pill>
  if (status === 'fail') return <Pill tone="fail">Fail</Pill>
  return <Pill tone="muted">Not scored</Pill>
}

export function Command({ children }) {
  return (
    <code className="ev-command">
      <Terminal size={13} aria-hidden="true" />
      {children}
    </code>
  )
}

/** Where a report came from and whether it can still be trusted. */
export function ReportMeta({ kind, entry }) {
  const data = entry?.data
  return (
    <div className={`ev-meta ${entry?.stale ? 'ev-meta-stale' : ''}`}>
      <span className="ev-meta-item">
        <strong>{REPORT_LABELS[kind]}</strong> report generated {formatDateTime(data?.generated_at)} (
        {formatAge(entry?.age_hours)})
      </span>
      {entry?.stale ? (
        <Pill tone="warn">Stale: {entry.stale_reasons.join('; ')}</Pill>
      ) : (
        <Pill tone="pass">Up to date with the code</Pill>
      )}
      {data?.command && <Command>{data.command}</Command>}
    </div>
  )
}

/** Renders children(data) when the report exists and is readable; otherwise says what is missing and how to fix it. */
export function ReportGate({ kind, entry, children, compact = false }) {
  if (!entry || entry.status !== 'ok') {
    const invalid = entry?.status === 'invalid'
    return (
      <div className={`ev-empty ${compact ? 'ev-empty-compact' : ''}`} role="status">
        <FileWarning size={compact ? 18 : 26} aria-hidden="true" />
        <div>
          <p className="ev-empty-title">
            {REPORT_LABELS[kind]} report {invalid ? 'is unreadable or from an unsupported version' : 'has not been generated'}
          </p>
          <p className="ev-empty-text">
            Nothing is shown for it rather than guessing. Generate it from the repository root:
          </p>
          <Command>{REPORT_COMMANDS[kind]}</Command>
          <p className="ev-empty-text">or regenerate every report with</p>
          <Command>{REGENERATE_ALL}</Command>
        </div>
      </div>
    )
  }
  return (
    <>
      {!compact && <ReportMeta kind={kind} entry={entry} />}
      {children(entry.data)}
    </>
  )
}

export function Bar({ value, tone = 'pass' }) {
  const width = typeof value === 'number' ? Math.max(0, Math.min(100, value)) : 0
  return (
    <span className="ev-bar" aria-hidden="true">
      <span className={`ev-bar-fill ev-bar-${tone}`} style={{ width: `${width}%` }} />
    </span>
  )
}

export function SectionHeader({ title, description, children }) {
  return (
    <div className="ev-section-head">
      <div>
        <h1 className="ev-title">{title}</h1>
        {description && <p className="ev-lead">{description}</p>}
      </div>
      {children}
    </div>
  )
}

export function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
  return (
    <div className="ev-tooltip">
      <div className="ev-tooltip-label">{label}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="ev-tooltip-row">
          <span className="ev-tooltip-dot" style={{ background: p.color || p.fill }} />
          {p.name}: <strong>{p.value}</strong>
        </div>
      ))}
    </div>
  )
}

export const COLORS = {
  pass: '#16794a',
  fail: '#b42318',
  warn: '#c27a12',
  navy: '#1b2f5e',
  blue: '#2f5bd3',
  teal: '#0f766e',
  slate: '#94a3b8',
  grid: '#e7e6e0',
}
