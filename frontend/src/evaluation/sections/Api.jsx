import { useState } from 'react'
import { Bar as RBar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Network, Server } from 'lucide-react'
import { COLORS, ChartTooltip, MetricCard, Panel, Pill, ReportGate, SectionHeader } from '../components.jsx'
import { fileLabel } from '../data.js'

const ENDPOINT_TEXT = {
  '/api/health': 'GET: liveness check used by the chat header',
  '/api/chat': 'POST: one chat turn; runs handle() with the server\'s approval gate and refund ledger',
}

export default function Api({ reports }) {
  return (
    <>
      <SectionHeader title="API evaluation"
        description="Tests of the FastAPI layer (api/main.py) from the pytest report. Endpoint coverage is found in each test's source, including the helpers it calls; topic groups come from keywords in the test names." />
      <ReportGate kind="tests" entry={reports.tests}>
        {(tests) => <ApiBody tests={tests} />}
      </ReportGate>
    </>
  )
}

function outcomePill(o) {
  if (o === 'passed') return <Pill tone="pass">Passed</Pill>
  if (o === 'skipped') return <Pill tone="warn">Skipped</Pill>
  return <Pill tone="fail">{o === 'error' ? 'Error' : 'Failed'}</Pill>
}

function ApiBody({ tests }) {
  const api = tests.api
  const [group, setGroup] = useState('all')
  const s = api.summary
  const chart = api.groups.map((g) => ({ name: g.label, Tests: g.total }))
  const rows = api.tests.filter((t) => group === 'all' || t.group === group)
  const val = api.groups.find((g) => g.id === 'validation')
  const err = api.groups.find((g) => g.id === 'errors')

  return (
    <>
      {s.skipped > 0 && (
        <div className="ev-alert ev-alert-warn" role="status">
          {s.skipped} API tests were skipped in this run (FastAPI not usable in that Python). Regenerate the report
          with the project virtual environment for full coverage.
        </div>
      )}
      <div className="ev-grid ev-grid-4">
        <MetricCard label="API tests passed" value={`${s.passed} / ${s.total}`} icon={Network}
          tone={s.failed || s.error ? 'fail' : s.skipped ? 'warn' : 'pass'}
          detail={`${s.failed} failed · ${s.skipped} skipped · ${fileLabel(api.file)}`} />
        <MetricCard label="Endpoints exercised" value={api.endpoints.filter((e) => e.endpoint).length} icon={Server}
          detail={api.endpoints.filter((e) => e.endpoint).map((e) => e.endpoint).join(', ')} />
        <MetricCard label="Validation tests" value={val ? `${val.passed} / ${val.total}` : '—'}
          tone={val && !val.failed ? 'pass' : 'muted'} detail="Bad payloads get a plain 422; extra fields are ignored" />
        <MetricCard label="Error-handling tests" value={err ? `${err.passed} / ${err.total}` : '—'}
          tone={err && !err.failed ? 'pass' : 'muted'} detail="Crashes give a plain 500; approver errors count as no" />
      </div>

      <div className="ev-grid ev-grid-2">
        <Panel title="Endpoint coverage" subtitle="Tests whose source (or a helper it calls) requests the endpoint">
          <table className="ev-table ev-table-compact">
            <thead><tr><th>Endpoint</th><th className="num">Tests</th><th className="num">Passed</th></tr></thead>
            <tbody>
              {api.endpoints.map((e) => (
                <tr key={e.endpoint || 'internal'}>
                  <td>
                    {e.endpoint ? <span className="ev-mono">{e.endpoint}</span> : <em>{e.label}</em>}
                    <div className="ev-faint ev-small">{e.endpoint ? ENDPOINT_TEXT[e.endpoint] || '' : 'Ledger, approval gate and app setup, tested directly'}</div>
                  </td>
                  <td className="num">{e.total}</td>
                  <td className={`num ${e.failed ? 'ev-text-fail' : ''}`}>{e.passed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        <Panel title="Tests by topic" subtitle={`Grouping rule: ${api.group_rule}`}>
          <div className="ev-chart" style={{ height: 250 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chart} layout="vertical" margin={{ left: 8, right: 16 }}>
                <CartesianGrid horizontal={false} stroke={COLORS.grid} />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12 }} />
                <YAxis type="category" dataKey="name" width={190} tick={{ fontSize: 12 }} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(27,47,94,0.05)' }} />
                <RBar isAnimationActive={false} dataKey="Tests" fill={COLORS.navy} radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
      </div>

      <Panel title="API tests" subtitle={`${rows.length} shown`}
        actions={
          <select value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Topic">
            <option value="all">All topics</option>
            {api.groups.map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}
          </select>
        }>
        <div className="ev-table-wrap ev-table-scroll">
          <table className="ev-table">
            <thead><tr><th>Test</th><th>Topic</th><th>Endpoints</th><th>Result</th></tr></thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.name}>
                  <td className="ev-mono ev-small">{t.name}</td>
                  <td>{api.groups.find((g) => g.id === t.group)?.label || t.group}</td>
                  <td className="ev-mono ev-small">{t.endpoints.join(', ') || <span className="ev-faint">server internals</span>}</td>
                  <td>{outcomePill(t.outcome)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  )
}
