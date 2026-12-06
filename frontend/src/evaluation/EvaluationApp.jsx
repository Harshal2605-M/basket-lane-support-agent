import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Menu, RefreshCw, ShoppingBasket, X } from 'lucide-react'
import './evaluation.css'
import { REGENERATE_ALL, REPORT_LABELS, SECTIONS, fetchReports, formatDateTime } from './data.js'
import { Command } from './components.jsx'
import Overview from './sections/Overview.jsx'
import Golden from './sections/Golden.jsx'
import Mutation from './sections/Mutation.jsx'
import Compat from './sections/Compat.jsx'
import Safety from './sections/Safety.jsx'
import Refunds from './sections/Refunds.jsx'
import Api from './sections/Api.jsx'
import Limitations from './sections/Limitations.jsx'

const VIEWS = { overview: Overview, golden: Golden, mutation: Mutation, compat: Compat, safety: Safety,
  refunds: Refunds, api: Api, limitations: Limitations }

function readLocation() {
  const slug = window.location.pathname.replace(/^\/evaluation\/?/, '').split('/')[0]
  const section = SECTIONS.find((s) => s.slug === slug) || SECTIONS[0]
  return { section: section.id, params: new URLSearchParams(window.location.search) }
}

export default function EvaluationApp() {
  const [location, setLocation] = useState(readLocation)
  const [state, setState] = useState({ loading: true, error: null, data: null })
  const [menuOpen, setMenuOpen] = useState(false)

  const load = useCallback((signal) => {
    setState((s) => ({ ...s, loading: true, error: null }))
    fetchReports(signal)
      .then((data) => setState({ loading: false, error: null, data }))
      .catch((error) => {
        if (error.name !== 'AbortError') setState({ loading: false, error: error.message, data: null })
      })
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
    return () => controller.abort()
  }, [load])

  useEffect(() => {
    const onPop = () => setLocation(readLocation())
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    const label = SECTIONS.find((s) => s.id === location.section)?.label
    document.title = `${label} · Agent Evaluation · Basket Lane`
  }, [location.section])

  const navigate = useCallback((sectionId, params = {}) => {
    const section = SECTIONS.find((s) => s.id === sectionId) || SECTIONS[0]
    const query = new URLSearchParams(params).toString()
    const url = `/evaluation${section.slug ? `/${section.slug}` : ''}${query ? `?${query}` : ''}`
    window.history.pushState({}, '', url)
    setLocation(readLocation())
    setMenuOpen(false)
    window.scrollTo({ top: 0 })
  }, [])

  const View = VIEWS[location.section]
  const reports = state.data?.reports || {}
  const problems = Object.entries(reports).filter(([, e]) => e.status !== 'ok' || e.stale)

  return (
    <div className="ev-app">
      <aside className={`ev-sidebar ${menuOpen ? 'is-open' : ''}`} aria-label="Evaluation sections">
        <div className="ev-brand">
          <span className="ev-brand-mark" aria-hidden="true">
            <ShoppingBasket size={18} strokeWidth={2.2} />
          </span>
          <span>
            <span className="ev-brand-name">Basket Lane</span>
            <span className="ev-brand-sub">Agent Evaluation</span>
          </span>
          <button className="ev-icon-btn ev-close" onClick={() => setMenuOpen(false)} aria-label="Close menu">
            <X size={18} />
          </button>
        </div>
        <nav className="ev-nav">
          {SECTIONS.map(({ id, label, icon: Icon, slug }) => (
            <a key={id} href={`/evaluation${slug ? `/${slug}` : ''}`}
              className={`ev-nav-link ${location.section === id ? 'is-active' : ''}`}
              aria-current={location.section === id ? 'page' : undefined}
              onClick={(e) => { e.preventDefault(); navigate(id) }}>
              <Icon size={17} strokeWidth={2} aria-hidden="true" />
              {label}
            </a>
          ))}
        </nav>
        <div className="ev-sidebar-foot">
          <p>Offline evaluation of the support agent. Read-only.</p>
          <a href="/" className="ev-back">Open the customer support chat</a>
        </div>
      </aside>
      {menuOpen && <button className="ev-scrim" aria-label="Close menu" onClick={() => setMenuOpen(false)} />}

      <div className="ev-main">
        <header className="ev-topbar">
          <button className="ev-icon-btn ev-menu" onClick={() => setMenuOpen(true)} aria-label="Open menu">
            <Menu size={20} />
          </button>
          <div className="ev-topbar-text">
            <span className="ev-topbar-title">{SECTIONS.find((s) => s.id === location.section)?.label}</span>
            <span className="ev-topbar-sub">
              {state.data?.index?.generated_at
                ? `Latest evaluation run ${formatDateTime(state.data.index.generated_at)}`
                : 'No complete evaluation run recorded'}
            </span>
          </div>
          <button className="ev-btn" onClick={() => load()} disabled={state.loading}>
            <RefreshCw size={15} className={state.loading ? 'ev-spin' : ''} aria-hidden="true" />
            Reload reports
          </button>
        </header>

        <main className="ev-content">
          {state.error ? (
            <div className="ev-alert ev-alert-fail" role="alert">
              <AlertTriangle size={18} aria-hidden="true" />
              <div>
                <strong>Reports could not be loaded.</strong> {state.error}
              </div>
            </div>
          ) : state.loading && !state.data ? (
            <div className="ev-loading" role="status">
              <RefreshCw size={18} className="ev-spin" aria-hidden="true" /> Loading evaluation reports…
            </div>
          ) : (
            <>
              {problems.length > 0 && (
                <div className="ev-alert ev-alert-warn" role="status">
                  <AlertTriangle size={18} aria-hidden="true" />
                  <div>
                    <strong>Some reports are missing or stale.</strong>{' '}
                    {problems.map(([kind, e]) => `${REPORT_LABELS[kind]}: ${e.status !== 'ok' ? e.status : 'stale'}`)
                      .join(' · ')}
                    . Figures from a stale report describe the code as it was when the report was generated.
                    Regenerate with <Command>{REGENERATE_ALL}</Command>
                  </div>
                </div>
              )}
              <View reports={reports} index={state.data?.index} params={location.params} navigate={navigate} />
            </>
          )}
        </main>
      </div>
    </div>
  )
}
