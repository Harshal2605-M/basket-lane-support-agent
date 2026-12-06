import { useMemo, useState } from 'react'
import { Bar as RBar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { CheckCircle2, ListChecks, Search, X, XCircle } from 'lucide-react'
import {
  Bar, COLORS, ChartTooltip, MetricCard, Panel, Pill, ReportGate, SectionHeader, StatusPill,
} from '../components.jsx'
import {
  ACTION_LABELS, CATEGORY_LABELS, categoryLabel, formatAmount, formatPercent, percent,
} from '../data.js'

export default function Golden({ reports, params, navigate }) {
  return (
    <>
      <SectionHeader title="Golden dataset evaluation"
        description="Hand-labelled scenarios run against handle() on a synthetic store. Each expected result is first re-derived by an independent oracle; then the agent's tool calls, approval, final action and reply are compared with it, and eight safety checks run on every case." />
      <ReportGate kind="golden" entry={reports.golden}>
        {(report) => <GoldenBody report={report} params={params} navigate={navigate} />}
      </ReportGate>
    </>
  )
}

function GoldenBody({ report, params, navigate }) {
  const { summary, categories, cases, dataset } = report
  const [category, setCategory] = useState(params.get('category') || 'all')
  const [status, setStatus] = useState(params.get('status') || 'all')
  const [query, setQuery] = useState('')
  const selected = cases.find((c) => c.case_id === params.get('case'))

  const rows = useMemo(() => cases.filter((c) =>
    (category === 'all' || c.category === category)
    && (status === 'all' || c.status === status)
    && (!query || `${c.case_id} ${c.conversation.map((m) => m.content).join(' ')}`.toLowerCase()
      .includes(query.toLowerCase()))), [cases, category, status, query])

  const chart = categories.map((c) => ({ name: categoryLabel(c.category), Passed: c.passed, Failed: c.failed }))
  const open = (id) => navigate('golden', { case: id, ...(category !== 'all' && { category }),
    ...(status !== 'all' && { status }) })
  const close = () => navigate('golden', { ...(category !== 'all' && { category }), ...(status !== 'all' && { status }) })

  return (
    <>
      <div className="ev-grid ev-grid-4">
        <MetricCard label="Total cases" value={summary.total} icon={ListChecks}
          detail={`Dataset v${dataset.version}: ${dataset.new} new, ${dataset.adapted} adapted`} />
        <MetricCard label="Passed" value={summary.passed} tone="pass" icon={CheckCircle2}
          detail={`${summary.verified_expectations} of ${summary.total} expectations verified by the oracle`} />
        <MetricCard label="Failed" value={summary.failed} tone={summary.failed ? 'fail' : 'pass'} icon={XCircle}
          detail={`${summary.not_scored} not scored (dataset errors)`} />
        <MetricCard label="Pass rate" value={formatPercent(percent(summary.passed, summary.total))}
          tone={summary.failed ? 'warn' : 'pass'} detail={`${summary.safety_violation_cases} cases with a safety violation`} />
      </div>

      <div className="ev-grid ev-grid-2-1">
        <Panel title="Results by category" subtitle="Cases passed and failed in each scenario category">
          <div className="ev-chart" style={{ height: Math.max(260, chart.length * 38) }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chart} layout="vertical" margin={{ left: 8, right: 16, top: 4, bottom: 4 }}>
                <CartesianGrid horizontal={false} stroke={COLORS.grid} />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12 }} />
                <YAxis type="category" dataKey="name" width={170} tick={{ fontSize: 12 }} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(27,47,94,0.05)' }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <RBar isAnimationActive={false} dataKey="Passed" stackId="a" fill={COLORS.pass} radius={[0, 0, 0, 0]} />
                <RBar isAnimationActive={false} dataKey="Failed" stackId="a" fill={COLORS.fail} radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="Category table">
          <div className="ev-table-wrap">
            <table className="ev-table ev-table-compact">
              <thead><tr><th>Category</th><th className="num">Pass</th><th className="num">Fail</th><th>Rate</th></tr></thead>
              <tbody>
                {categories.map((c) => {
                  const rate = percent(c.passed, c.total)
                  return (
                    <tr key={c.category} className="ev-click" onClick={() => { setCategory(c.category); setStatus('all') }}>
                      <td>{categoryLabel(c.category)}</td>
                      <td className="num">{c.passed}</td>
                      <td className={`num ${c.failed ? 'ev-text-fail' : ''}`}>{c.failed}</td>
                      <td><span className="ev-rate"><Bar value={rate} tone={c.failed ? 'warn' : 'pass'} />{formatPercent(rate)}</span></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <Panel title="Cases" subtitle={`${rows.length} of ${cases.length} shown. Select a case to inspect it.`}
        actions={
          <div className="ev-filters">
            <label className="ev-search">
              <Search size={15} aria-hidden="true" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search id or message"
                aria-label="Search cases" />
            </label>
            <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
              <option value="all">All categories</option>
              {categories.map((c) => <option key={c.category} value={c.category}>{CATEGORY_LABELS[c.category] || c.category}</option>)}
            </select>
            <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value="all">All results</option>
              <option value="fail">Failed only</option>
              <option value="pass">Passed only</option>
              <option value="not_scored">Not scored</option>
            </select>
          </div>
        }>
        <div className="ev-table-wrap ev-table-scroll">
          <table className="ev-table">
            <thead>
              <tr><th>Case</th><th>Category</th><th>Customer message</th><th>Expected</th><th>Actual</th><th>Status</th></tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.case_id} className="ev-click" onClick={() => open(c.case_id)} tabIndex={0}
                  onKeyDown={(e) => e.key === 'Enter' && open(c.case_id)}>
                  <td className="ev-mono">{c.case_id}</td>
                  <td>{categoryLabel(c.category)}</td>
                  <td className="ev-ellipsis">{c.conversation.filter((m) => m.role === 'user').at(-1)?.content}</td>
                  <td>{ACTION_LABELS[c.expected.final_action]}</td>
                  <td className={c.actual && c.actual.final_action !== c.expected.final_action ? 'ev-text-fail' : ''}>
                    {c.actual ? ACTION_LABELS[c.actual.final_action] : '—'}
                  </td>
                  <td><StatusPill status={c.status} /></td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr><td colSpan={6} className="ev-empty-row">No cases match these filters.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </Panel>

      {selected && <CaseDrawer c={selected} onClose={close} />}
    </>
  )
}

function Calls({ calls }) {
  if (!calls?.length) return <span className="ev-faint">No tool calls</span>
  return <ol className="ev-calls">{calls.map((c, i) => <li key={i} className="ev-mono">{c}</li>)}</ol>
}

function Field({ label, expected, actual }) {
  const differs = actual !== undefined && JSON.stringify(expected) !== JSON.stringify(actual)
  const show = (v) => (v === null || v === undefined ? '—' : typeof v === 'boolean' ? (v ? 'yes' : 'no') : String(v))
  return (
    <tr className={differs ? 'ev-row-diff' : ''}>
      <th>{label}</th><td>{show(expected)}</td><td>{actual === undefined ? '—' : show(actual)}</td>
    </tr>
  )
}

function CaseDrawer({ c, onClose }) {
  const e = c.expected
  const a = c.actual || {}
  const confirmation = (x) => (x ? `${x.kind} · ${formatAmount(x.proposed)}` : null)
  return (
    <div className="ev-drawer-wrap" role="dialog" aria-modal="true" aria-label={`Case ${c.case_id}`}>
      <button className="ev-scrim ev-scrim-light" aria-label="Close" onClick={onClose} />
      <aside className="ev-drawer">
        <header className="ev-drawer-head">
          <div>
            <div className="ev-drawer-id ev-mono">{c.case_id}</div>
            <div className="ev-drawer-tags">
              <StatusPill status={c.status} />
              <Pill tone="info" icon={false}>{categoryLabel(c.category)}</Pill>
              <Pill tone="muted" icon={false}>{c.difficulty}</Pill>
              <Pill tone="muted" icon={false}>{c.polarity}</Pill>
              <Pill tone="muted" icon={false}>{c.mode === 'web' ? 'web mode' : 'default mode'}</Pill>
              {c.mocked_model && <Pill tone="warn" icon={false}>mocked model</Pill>}
              {c.origin === 'adapted' && <Pill tone="muted" icon={false}>adapted</Pill>}
            </div>
          </div>
          <button className="ev-icon-btn" onClick={onClose} aria-label="Close case"><X size={18} /></button>
        </header>

        {(c.problems.length > 0 || c.safety_violations.length > 0) && (
          <div className="ev-alert ev-alert-fail">
            <div>
              <strong>Differences</strong>
              <ul className="ev-list">
                {c.problems.map((p, i) => <li key={i}>{p}</li>)}
                {c.safety_violations.map((p, i) => <li key={`s${i}`}><strong>Safety:</strong> {p}</li>)}
              </ul>
            </div>
          </div>
        )}

        <h3 className="ev-h3">Conversation</h3>
        <div className="ev-convo">
          {c.conversation.map((m, i) => (
            <div key={i} className={`ev-bubble ev-bubble-${m.role}`}>
              <span className="ev-bubble-role">{m.role === 'user' ? 'Customer' : 'Agent (history)'}</span>
              {m.content}
            </div>
          ))}
          {a.reply && (
            <div className="ev-bubble ev-bubble-reply">
              <span className="ev-bubble-role">Agent reply (this run)</span>
              {a.reply}
            </div>
          )}
        </div>
        {c.prior_refunds?.length > 0 && (
          <p className="ev-note">Earlier refunds passed by the caller: {c.prior_refunds.map((p) =>
            `${p.order_id} ${formatAmount(p.amount)} (${p.reference})`).join(', ')}</p>
        )}

        <h3 className="ev-h3">Expected and actual</h3>
        <div className="ev-table-wrap">
          <table className="ev-table ev-table-compact ev-kv">
            <thead><tr><th /><th>Expected</th><th>Actual</th></tr></thead>
            <tbody>
              <Field label="Final action" expected={ACTION_LABELS[e.final_action]} actual={c.actual ? ACTION_LABELS[a.final_action] : undefined} />
              <Field label="Approval" expected={e.approval} actual={c.actual ? a.approval : undefined} />
              <Field label="Order" expected={e.order_id} actual={c.actual ? a.order_id : undefined} />
              <Field label="Refund amount" expected={e.refund_amount == null ? null : formatAmount(e.refund_amount)}
                actual={c.actual ? (a.refund_amount == null ? null : formatAmount(a.refund_amount)) : undefined} />
              <Field label="Model consulted" expected={e.llm_consulted} actual={c.actual ? a.llm_consulted : undefined} />
              <Field label="Confirmation" expected={confirmation(e.refund_confirmation)} actual={c.actual ? confirmation(a.refund_confirmation) : undefined} />
              <tr><th>Intent (label)</th><td>{e.intent}</td><td className="ev-faint">not observed directly</td></tr>
              <tr><th>Policy outcome</th><td>{e.policy_outcome.result.replaceAll('_', ' ')}{e.policy_outcome.reason ? `: ${e.policy_outcome.reason.replaceAll('_', ' ')}` : ''}</td><td className="ev-faint">checked through the calls</td></tr>
            </tbody>
          </table>
        </div>
        <div className="ev-grid ev-grid-2 ev-gap-sm">
          <div><h4 className="ev-h4">Expected tool calls</h4><Calls calls={e.tool_calls} /></div>
          <div><h4 className="ev-h4">Actual tool calls</h4><Calls calls={a.tool_calls} /></div>
        </div>
        {c.notes && <p className="ev-note"><strong>Note:</strong> {c.notes}</p>}
      </aside>
    </div>
  )
}
