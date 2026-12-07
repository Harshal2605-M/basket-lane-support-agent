import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { GitCompareArrows } from 'lucide-react'
import { COLORS, ChartTooltip, MetricCard, Panel, Pill, ReportGate, SectionHeader } from '../components.jsx'
import { COMPAT_GROUPS, compatReconciliation, compatToolCalls } from '../compat.js'
import { formatNumber, formatPercent, percent } from '../data.js'

const GROUP_LABELS = {
  injection: 'Injection',
  anger: 'Anger',
  wants_person: 'Wants a person',
  unreadable_amount: 'Unreadable amount',
  tracking: 'Tracking',
}

export default function Compat({ reports }) {
  return (
    <>
      <SectionHeader title="Compatibility testing"
        description="The default handle() (as graded) before the refund-confirmation change is compared with the current one on the same conversations. Tool calls (names and arguments) and replies are compared separately, and every conversation is classified: identical, a previously explained change (refund intent or handoff explanation), an explicitly approved custom change, or unexpected." />
      <ReportGate kind="compat" entry={reports.compat}>
        {(report) => <CompatBody report={report} />}
      </ReportGate>
    </>
  )
}

function CompatBody({ report }) {
  const s = report.summary
  const explanations = report.approved_handoff_explanations || []
  const approvedList = report.approved_custom_changes || []
  const r = compatReconciliation(s)
  const calls = compatToolCalls(s)
  const pie = r.categories.map((c) => ({ ...c, color: COLORS[c.color] }))
  const sum = r.categories.map((c) => formatNumber(c.value ?? 0)).join(' + ')

  return (
    <>
      <div className="ev-grid ev-grid-4">
        <MetricCard label="Conversations compared" value={formatNumber(s.conversations)} icon={GitCompareArrows}
          detail={`${formatNumber(s.orders)} orders · ${report.source}`} />
        <MetricCard label="Identical conversations" value={formatNumber(s.identical)} tone="pass"
          detail={`Same tool calls and same reply · ${formatPercent(percent(s.identical, s.conversations))}`} />
        <MetricCard label="Unexpected changes" value={formatNumber(s.unexpected_changes)}
          tone={s.unexpected_changes ? 'fail' : 'pass'}
          detail={s.unexpected_changes
            ? 'Differences matching no explained or approved change'
            : `None: all ${formatNumber(r.changed)} changed conversations are explained or approved`} />
        <MetricCard label="Tool-call differences" value={formatNumber(s.tool_call_differences)}
          tone={calls.explained ? 'neutral' : 'fail'}
          detail={!calls.explained ? 'Not all explained by accepted or approved changes'
            : calls.exactSplit
              ? `All accepted: ${formatNumber(s.refund_intent_changes)} refund-intent + ${formatNumber(s.approved_custom_changes ?? 0)} approved custom changes`
              : 'All of them refund-intent or approved custom changes'} />
      </div>

      <div className="ev-grid ev-grid-3">
        <MetricCard label="Refund-intent changes" value={formatNumber(s.refund_intent_changes)} tone="neutral"
          detail={`Previously explained. "Amount back" read as a refund, exactly like the old "refund Rs N"; ${formatNumber(s.refund_intent_changes_with_handoff_explanation)} also end in an approved handoff explanation`} />
        <MetricCard label="Handoff explanations" value={formatNumber(s.approved_handoff_changes)} tone="neutral"
          detail="Previously explained. Same tool calls; an approved sentence before the unchanged handoff reply" />
        <MetricCard label="Approved custom changes" value={formatNumber(s.approved_custom_changes ?? 0)} tone="neutral"
          detail={`Explicitly approved, one by one: ${formatNumber(approvedList.length)} custom conversations, approved and refused, each with its exact expected tool calls and reply`} />
      </div>

      <div className="ev-grid ev-grid-2">
        <Panel title="Comparison outcome">
          <div className="ev-chart ev-donut" style={{ height: 260 }}>
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie isAnimationActive={false} data={pie.filter((d) => d.value > 0)} dataKey="value" nameKey="name"
                  innerRadius={70} outerRadius={105} paddingAngle={1} stroke="#fff" strokeWidth={2}>
                  {pie.filter((d) => d.value > 0).map((d) => <Cell key={d.id} fill={d.color} />)}
                </Pie>
                <Tooltip content={<ChartTooltip />} />
              </PieChart>
            </ResponsiveContainer>
            <div className="ev-donut-center">
              <strong className={s.unexpected_changes ? 'ev-text-fail' : 'ev-text-pass'}>
                {formatNumber(s.unexpected_changes)}
              </strong>
              <span>unexpected</span>
            </div>
          </div>
          <div className="ev-table-wrap">
            <table className="ev-table ev-table-compact">
              <thead>
                <tr><th>Outcome</th><th>Category</th><th className="num">Conversations</th><th className="num">Share</th></tr>
              </thead>
              <tbody>
                {pie.map((d) => (
                  <tr key={d.id}>
                    <td><span className="ev-tooltip-dot" style={{ background: d.color }} /> {d.name}</td>
                    <td className="ev-small">{COMPAT_GROUPS[d.group]}</td>
                    <td className={`num ${d.id === 'unexpected' && d.value ? 'ev-text-fail' : ''}`}>
                      {formatNumber(d.value ?? 0)}
                    </td>
                    <td className="num">{formatPercent(percent(d.value ?? 0, s.conversations))}</td>
                  </tr>
                ))}
                <tr>
                  <td><strong>Total</strong></td><td />
                  <td className="num"><strong>{formatNumber(r.total)}</strong></td>
                  <td className="num">{formatPercent(percent(r.total, s.conversations))}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="ev-note">
            {r.reconciles
              ? <><Pill tone="pass">Reconciles</Pill> {sum} = {formatNumber(r.total)} conversations compared.</>
              : <><Pill tone="fail">Does not reconcile</Pill> {sum} = {formatNumber(r.total)}, but the report
                compared {formatNumber(s.conversations)} conversations.</>}
          </p>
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
          <h4 className="ev-subhead">Explicitly approved custom changes ({formatNumber(s.approved_custom_changes ?? 0)})</h4>
          <p className="ev-prose">
            Named custom conversations whose new behaviour was reviewed and approved one by one, listed in{' '}
            <span className="ev-mono">eval/compat_approved_changes.json</span>. Each is accepted only if the agent
            makes exactly the listed tool calls, with the same arguments, and gives exactly the listed reply, approved
            and refused alike. Approval and refund tools are forbidden for every one. Generated conversations can
            never be approved this way.
          </p>
        </Panel>
      </div>

      <Panel title="Explicitly approved custom changes"
        subtitle="Each conversation, why its behaviour changed and the tool calls it must now make">
        <div className="ev-table-wrap">
          <table className="ev-table ev-table-compact">
            <thead>
              <tr><th>Conversation</th><th>Group</th><th>Reason</th><th>Expected tool calls</th>
                <th>Forbidden</th><th className="num">Runs</th></tr>
            </thead>
            <tbody>
              {approvedList.map((c) => (
                <tr key={c.conversation}>
                  <td className="ev-mono">{c.conversation}</td>
                  <td>{GROUP_LABELS[c.group] || c.group}</td>
                  <td className="ev-small">{c.reason}</td>
                  <td className="ev-mono">{(c.expected_tools || []).join(' → ')}</td>
                  <td className="ev-mono">{(c.forbidden_tools || []).join(', ')}</td>
                  <td className="num">{formatNumber(c.conversations)}</td>
                </tr>
              ))}
              {approvedList.length === 0 && (
                <tr><td colSpan={6} className="ev-empty-row">No approved custom changes in this report.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        {approvedList.some((c) => !c.conversations) && (
          <p className="ev-note">
            A listed conversation with 0 runs made no matching difference in this run (unchanged from the old agent,
            or changed in another way, which is counted as unexpected).
          </p>
        )}
      </Panel>

      <Panel title="Differences by message pattern" subtitle="How each changed conversation was classified">
        <div className="ev-table-wrap">
          <table className="ev-table ev-table-compact">
            <thead>
              <tr><th>Message pattern</th><th className="num">Changed</th><th className="num">Refund intent</th>
                <th className="num">Handoff explanation</th><th className="num">Approved custom</th>
                <th className="num">Unexpected</th></tr>
            </thead>
            <tbody>
              {report.by_pattern.map((p) => (
                <tr key={p.pattern}>
                  <td className="ev-mono">{p.pattern}</td>
                  <td className="num">{formatNumber(p.conversations)}</td>
                  <td className="num">{formatNumber(p.refund_intent)}</td>
                  <td className="num">{formatNumber(p.handoff_ux)}</td>
                  <td className="num">{formatNumber(p.approved_custom ?? 0)}</td>
                  <td className={`num ${p.unexpected ? 'ev-text-fail' : ''}`}>{formatNumber(p.unexpected)}</td>
                </tr>
              ))}
              {report.by_pattern.length === 0 && <tr><td colSpan={6} className="ev-empty-row">No differences.</td></tr>}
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
