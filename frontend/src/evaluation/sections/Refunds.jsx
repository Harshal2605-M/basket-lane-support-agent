import { Bar as RBar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { COLORS, ChartTooltip, MetricCard, Panel, Pill, ReportGate, SectionHeader } from '../components.jsx'
import { fileLabel, formatPercent, percent } from '../data.js'

const REFUND_FILES = ['tests/test_refund_flow.py', 'tests/test_policy.py']

export default function Refunds({ reports, navigate }) {
  return (
    <>
      <SectionHeader title="Refund evaluation"
        description="Refund behaviour across the golden dataset, grouped by a rule on each case's own data (shown with each group), plus the unit-test files dedicated to the refund policy and the web refund-confirmation flow." />
      <ReportGate kind="golden" entry={reports.golden}>
        {(golden) => <RefundBody golden={golden} tests={reports.tests?.status === 'ok' ? reports.tests.data : null}
          navigate={navigate} />}
      </ReportGate>
    </>
  )
}

function RefundBody({ golden, tests, navigate }) {
  const groups = golden.refund_groups
  const byId = Object.fromEntries(golden.cases.map((c) => [c.case_id, c]))
  const chart = groups.map((g) => ({ name: g.label, Passed: g.passed, Failed: g.failed }))
  const files = (tests?.files || []).filter((f) => REFUND_FILES.includes(f.file))
  const apiRefunds = tests?.api?.groups?.find((g) => g.id === 'refunds')

  return (
    <>
      <div className="ev-grid ev-grid-4">
        {groups.map((g) => (
          <MetricCard key={g.id} label={g.label} value={`${g.passed} / ${g.total}`}
            tone={!g.total ? 'muted' : g.failed ? 'fail' : 'pass'}
            detail={g.total ? `${formatPercent(percent(g.passed, g.total))} of golden cases passed` : 'No cases in this group'} />
        ))}
      </div>

      <div className="ev-grid ev-grid-2-1">
        <Panel title="Golden cases by refund scenario" subtitle="A case can belong to several groups">
          <div className="ev-chart" style={{ height: Math.max(280, chart.length * 38) }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chart} layout="vertical" margin={{ left: 8, right: 16, top: 4, bottom: 4 }}>
                <CartesianGrid horizontal={false} stroke={COLORS.grid} />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12 }} />
                <YAxis type="category" dataKey="name" width={180} tick={{ fontSize: 12 }} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(27,47,94,0.05)' }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <RBar isAnimationActive={false} dataKey="Passed" stackId="a" fill={COLORS.pass} />
                <RBar isAnimationActive={false} dataKey="Failed" stackId="a" fill={COLORS.fail} radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="Refund unit and API tests" subtitle="From the pytest report">
          {!tests ? (
            <p className="ev-faint">The test-suite report is missing.</p>
          ) : (
            <table className="ev-table ev-table-compact">
              <thead><tr><th>Tests</th><th className="num">Passed</th><th>Status</th></tr></thead>
              <tbody>
                {files.map((f) => (
                  <tr key={f.file}>
                    <td className="ev-mono">{fileLabel(f.file)}</td>
                    <td className="num">{f.passed} / {f.total}</td>
                    <td>{f.failed || f.error ? <Pill tone="fail">Failures</Pill> : f.skipped ? <Pill tone="warn">Skipped</Pill> : <Pill tone="pass">Pass</Pill>}</td>
                  </tr>
                ))}
                {apiRefunds && (
                  <tr>
                    <td>API: refunds, approval, references</td>
                    <td className="num">{apiRefunds.passed} / {apiRefunds.total}</td>
                    <td>{apiRefunds.failed || apiRefunds.error ? <Pill tone="fail">Failures</Pill> : <Pill tone="pass">Pass</Pill>}</td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
          <p className="ev-note">test_refund_flow.py covers the web confirmation flow (partial or full, change of mind,
            earlier refunds, wording); test_policy.py covers the policy function's limits.</p>
        </Panel>
      </div>

      <Panel title="Scenario groups" subtitle="How each group is defined, and its cases. Select a case to inspect it.">
        <div className="ev-table-wrap">
          <table className="ev-table">
            <thead><tr><th>Group</th><th>Rule</th><th className="num">Passed</th><th>Cases</th></tr></thead>
            <tbody>
              {groups.map((g) => (
                <tr key={g.id}>
                  <td><strong>{g.label}</strong></td>
                  <td className="ev-small">{g.rule}</td>
                  <td className="num">{g.passed} / {g.total}</td>
                  <td>
                    <div className="ev-chips">
                      {g.case_ids.map((id) => (
                        <button key={id} className={`ev-chip ${byId[id]?.status === 'fail' ? 'ev-chip-fail' : ''}`}
                          onClick={() => navigate('golden', { case: id })}>{id}</button>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  )
}
