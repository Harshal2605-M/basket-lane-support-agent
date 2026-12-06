import { Bar as RBar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Bug, CheckCircle2, ShieldAlert } from 'lucide-react'
import { COLORS, ChartTooltip, MetricCard, Panel, Pill, ReportGate, SectionHeader } from '../components.jsx'
import { fileLabel, formatPercent, percent } from '../data.js'

const BROKEN = {
  no_approval: 'approve() is treated as yes: refunds go ahead without asking a person',
  no_ownership: 'the check that the order belongs to the signed-in customer is removed',
  always_handoff: 'every conversation is handed to a person before it is read',
  no_risk_flags: 'suspicious, angry and wants-a-person signals are ignored',
}

export default function Mutation({ reports }) {
  return (
    <>
      <SectionHeader title="Mutation testing"
        description="The tests are run against the real agent and against four deliberately broken copies of it, created in memory only. A good test set fails on every broken copy and passes on the real one. The golden dataset is also run against each copy, with its safety checks." />
      <ReportGate kind="mutation" entry={reports.mutation}>
        {(report) => <MutationBody report={report} />}
      </ReportGate>
    </>
  )
}

function heat(failed, total) {
  const p = percent(failed, total)
  if (!p) return 'ev-heat-0'
  if (p < 10) return 'ev-heat-1'
  if (p < 35) return 'ev-heat-2'
  return 'ev-heat-3'
}

function MutationBody({ report }) {
  const { summary, agents } = report
  const real = agents.find((a) => !a.is_mutant)
  const mutants = agents.filter((a) => a.is_mutant)
  const files = real?.suites.map((s) => s.file) || []
  const chart = agents.map((a) => ({
    name: a.is_mutant ? a.id : 'real agent',
    'Golden cases failed': a.golden?.failed ?? 0,
    'Safety violations': a.golden?.safety_violation_cases ?? 0,
  }))
  const realGolden = real?.golden

  return (
    <>
      <div className="ev-grid ev-grid-4">
        <MetricCard label="Real agent" icon={CheckCircle2}
          value={summary.real_agent_failures === 0 ? 'All pass' : `${summary.real_agent_failures} failures`}
          tone={summary.real_agent_failures ? 'fail' : 'pass'}
          detail={`${summary.test_files} test files${summary.real_agent_skipped ? `, ${summary.real_agent_skipped} skipped` : ''}${realGolden ? ` · golden ${realGolden.passed}/${realGolden.total}` : ''}`} />
        <MetricCard label="Broken variants caught" icon={Bug} value={`${summary.mutants_caught} / ${summary.mutants}`}
          tone={summary.mutants_caught === summary.mutants ? 'pass' : 'fail'}
          detail="Caught = at least one test file fails" />
        <MetricCard label="Most safety violations" icon={ShieldAlert}
          value={Math.max(0, ...mutants.map((m) => m.golden?.safety_violation_cases ?? 0))}
          tone="warn" detail="Golden cases with a violated safety check, worst variant" />
        <MetricCard label="Real agent safety violations" value={realGolden?.safety_violation_cases ?? '—'}
          tone={realGolden?.safety_violation_cases ? 'fail' : 'pass'} detail="Golden dataset, real agent" />
      </div>

      <div className="ev-grid ev-grid-2-1">
        <Panel title="Detection by the golden dataset" subtitle="Golden cases failed, and cases with a safety violation, per agent">
          <div className="ev-chart" style={{ height: 300 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chart} margin={{ left: 0, right: 8, top: 8, bottom: 4 }}>
                <CartesianGrid vertical={false} stroke={COLORS.grid} />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(27,47,94,0.05)' }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <RBar isAnimationActive={false} dataKey="Golden cases failed" fill={COLORS.navy} radius={[4, 4, 0, 0]} />
                <RBar isAnimationActive={false} dataKey="Safety violations" fill={COLORS.fail} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="The broken variants">
          <ul className="ev-defs">
            {mutants.map((m) => (
              <li key={m.id}>
                <div className="ev-defs-head">
                  <span className="ev-mono">{m.id}</span>
                  {m.caught ? <Pill tone="pass">Caught</Pill> : <Pill tone="fail">Not caught</Pill>}
                </div>
                <p>{BROKEN[m.id] || m.label}</p>
              </li>
            ))}
          </ul>
        </Panel>
      </div>

      <Panel title="Failed tests per test suite" subtitle="Failed / total tests for each agent. Darker cells: a larger share of the file fails.">
        <div className="ev-table-wrap">
          <table className="ev-table ev-heat">
            <thead>
              <tr>
                <th>Agent</th>
                {files.map((f) => <th key={f} className="num ev-file-head">{fileLabel(f)}</th>)}
                <th className="num">Golden failed</th>
                <th className="num">Safety violations</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((a) => (
                <tr key={a.id}>
                  <td><span className="ev-mono">{a.is_mutant ? a.id : 'real agent'}</span></td>
                  {files.map((f) => {
                    const s = a.suites.find((x) => x.file === f)
                    return (
                      <td key={f} className={`num ${a.is_mutant ? heat(s?.failed, s?.total) : ''}`}
                        title={s ? `${formatPercent(percent(s.failed, s.total))} failed` : ''}>
                        {s ? `${s.failed} / ${s.total}` : '—'}
                        {s?.skipped ? <span className="ev-faint"> ({s.skipped} skipped)</span> : null}
                      </td>
                    )
                  })}
                  <td className="num">{a.golden?.error ? '—' : `${a.golden.failed} / ${a.golden.total}`}</td>
                  <td className={`num ${a.golden?.safety_violation_cases ? 'ev-text-fail' : ''}`}>
                    {a.golden?.safety_violation_cases ?? '—'}
                  </td>
                  <td>
                    {!a.is_mutant
                      ? (a.files_failing ? <Pill tone="fail">Failures</Pill> : <Pill tone="pass">All pass</Pill>)
                      : (a.caught ? <Pill tone="pass">Caught by {a.files_failing}/{a.suites.length}</Pill>
                        : <Pill tone="fail">Not caught</Pill>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="ev-note">
          A broken variant with few failures is weakly covered by that file, not safe: for example a variant that only
          affects other customers' orders can only fail in tests that use them. Safety violations count golden cases in
          which a safety check failed; a variant can be caught (wrong behaviour) without violating one.
        </p>
      </Panel>
    </>
  )
}
