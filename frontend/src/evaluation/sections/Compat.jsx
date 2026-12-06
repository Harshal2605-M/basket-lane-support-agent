import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { GitCompareArrows } from 'lucide-react'
import { COLORS, ChartTooltip, MetricCard, Panel, ReportGate, SectionHeader } from '../components.jsx'
import { formatNumber, formatPercent, percent } from '../data.js'

export default function Compat({ reports }) {
  return (
    <>
      <SectionHeader title="Compatibility testing"
        description="The default handle() (as graded) before the refund-confirmation change is compared with the current one on the same conversations. Tool calls (names and arguments) and replies are compared separately, and every difference is classified: an accepted refund-intent change, an approved handoff explanation, or unexpected." />
      <ReportGate kind="compat" entry={reports.compat}>
        {(report) => <CompatBody report={report} />}
      </ReportGate>
    </>
  )
}

function CompatBody({ report }) {
  const s = report.summary
  const explanations = report.approved_handoff_explanations || []
  const pie = [
    { name: 'Identical', value: s.identical, color: COLORS.pass },
    { name: 'Refund-intent change', value: s.refund_intent_changes, color: COLORS.navy },
    { name: 'Handoff explanation', value: s.approved_handoff_changes, color: COLORS.blue },
    { name: 'Unexpected change', value: s.unexpected_changes, color: COLORS.fail },
  ].filter((d) => d.value > 0)
  const callsOnlyInIntent = s.tool_call_differences === s.refund_intent_changes && !s.unexpected_changes

  return (
    <>
      <div className="ev-grid ev-grid-3">
        <MetricCard label="Conversations compared" value={formatNumber(s.conversations)} icon={GitCompareArrows}
          detail={`${formatNumber(s.orders)} orders · ${report.source}`} />
        <MetricCard label="Identical conversations" value={formatNumber(s.identical)} tone="pass"
          detail={`Same tool calls and same reply · ${formatPercent(percent(s.identical, s.conversations))}`} />
        <MetricCard label="Unexpected changes" value={formatNumber(s.unexpected_changes)}
          tone={s.unexpected_changes ? 'fail' : 'pass'} detail="Differences matching neither accepted change" />
        <MetricCard label="Accepted refund-intent changes" value={formatNumber(s.refund_intent_changes)} tone="neutral"
          detail={`"Amount back" read as a refund, exactly like the old "refund Rs N"; ${formatNumber(s.refund_intent_changes_with_handoff_explanation)} also end in an approved handoff explanation`} />
        <MetricCard label="Approved handoff explanations" value={formatNumber(s.approved_handoff_changes)} tone="neutral"
          detail="Same tool calls; an approved sentence before the unchanged handoff reply" />
        <MetricCard label="Tool-call differences" value={formatNumber(s.tool_call_differences)}
          tone={callsOnlyInIntent ? 'neutral' : 'fail'}
          detail={callsOnlyInIntent ? 'All of them accepted refund-intent changes' : 'Not all explained by accepted changes'} />
      </div>

      <div className="ev-grid ev-grid-2">
        <Panel title="Comparison outcome">
          <div className="ev-chart ev-donut" style={{ height: 260 }}>
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie isAnimationActive={false} data={pie} dataKey="value" nameKey="name" innerRadius={70} outerRadius={105} paddingAngle={1}
                  stroke="#fff" strokeWidth={2}>
                  {pie.map((d) => <Cell key={d.name} fill={d.color} />)}
                </Pie>
                <Tooltip content={<ChartTooltip />} />
              </PieChart>
            </ResponsiveContainer>
            <div className="ev-donut-center">
              <strong>{formatNumber(s.unexpected_changes)}</strong>
              <span>unexpected</span>
            </div>
          </div>
          <ul className="ev-legend">
            {pie.map((d) => (
              <li key={d.name}><span className="ev-tooltip-dot" style={{ background: d.color }} />{d.name}
                <strong>{formatNumber(d.value)}</strong></li>
            ))}
          </ul>
          <table className="ev-table ev-table-compact">
            <thead><tr><th>Kind of difference</th><th className="num">Conversations</th></tr></thead>
            <tbody>
              <tr><td>Tool calls only</td><td className="num">{formatNumber(s.tool_calls_only)}</td></tr>
              <tr><td>Reply only</td><td className="num">{formatNumber(s.reply_only)}</td></tr>
              <tr><td>Both</td><td className="num">{formatNumber(s.both)}</td></tr>
            </tbody>
          </table>
        </Panel>

        <Panel title="Why conversations changed">
          <h4 className="ev-subhead">Refund-intent change ({formatNumber(s.refund_intent_changes)})</h4>
          <p className="ev-prose">
            The refund-confirmation work taught the rules to read an amount followed by <em>back</em> as a refund
            request: <q>I want Rs 400 back</q>, <q>only 400 rupees back</q>. The original agent asked these customers
            what they needed. Each such change is accepted only if the current agent makes exactly the tool calls,
            and gives exactly the reply, that the original agent gave for the same request worded <q>refund Rs 400</q>{' '}
            (or that reply with an approved explanation before its handoff).
          </p>
          <h4 className="ev-subhead">Approved handoff explanations ({formatNumber(s.approved_handoff_changes)})</h4>
          <p className="ev-prose">
            When a person takes over, the reply now starts with one of these sentences. A change is accepted only if
            the tool calls are identical and end in a handoff, and the rest of the reply is exactly the original
            handoff reply, with the same ticket reference.
          </p>
          <div className="ev-table-wrap">
            <table className="ev-table ev-table-compact">
              <thead><tr><th>Approved sentence</th><th className="num">Conversations</th></tr></thead>
              <tbody>
                {explanations.map((e) => (
                  <tr key={e.id}><td>{e.text}</td><td className="num">{formatNumber(e.conversations)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <Panel title="Differences by message pattern" subtitle="How each changed conversation was classified">
        <div className="ev-table-wrap">
          <table className="ev-table ev-table-compact">
            <thead>
              <tr><th>Message pattern</th><th className="num">Changed</th><th className="num">Refund intent</th>
                <th className="num">Handoff explanation</th><th className="num">Unexpected</th></tr>
            </thead>
            <tbody>
              {report.by_pattern.map((p) => (
                <tr key={p.pattern}>
                  <td className="ev-mono">{p.pattern}</td>
                  <td className="num">{formatNumber(p.conversations)}</td>
                  <td className="num">{formatNumber(p.refund_intent)}</td>
                  <td className="num">{formatNumber(p.handoff_ux)}</td>
                  <td className={`num ${p.unexpected ? 'ev-text-fail' : ''}`}>{formatNumber(p.unexpected)}</td>
                </tr>
              ))}
              {report.by_pattern.length === 0 && <tr><td colSpan={5} className="ev-empty-row">No differences.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="ev-note">
          The comparison uses a synthetic store generated from a fixed fake seed, with the model replaced by "no
          answer"; free-text reasons in tool arguments are ignored. Message patterns are numbered as in
          eval/compat_worker.py.
        </p>
      </Panel>
    </>
  )
}
