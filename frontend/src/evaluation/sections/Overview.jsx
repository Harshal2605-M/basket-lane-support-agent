import { CheckCircle2, Clock, FlaskConical, GitCompareArrows, ListChecks, ShieldCheck } from 'lucide-react'
import { Command, MetricCard, Panel, Pill, SectionHeader } from '../components.jsx'
import {
  REGENERATE_ALL, REPORT_COMMANDS, REPORT_LABELS, SECTIONS, formatAge, formatDateTime, formatNumber, formatPercent,
  percent,
} from '../data.js'
import { compatReconciliation } from '../compat.js'

const ok = (entry) => entry?.status === 'ok'

export default function Overview({ reports, index, navigate }) {
  const tests = ok(reports.tests) ? reports.tests.data.summary : null
  const golden = ok(reports.golden) ? reports.golden.data.summary : null
  const compat = ok(reports.compat) ? reports.compat.data.summary : null
  const mutation = ok(reports.mutation) ? reports.mutation.data.summary : null
  const compatSplit = compat ? compatReconciliation(compat) : null
  const stamps = Object.values(reports).filter(ok).map((e) => e.data.generated_at).sort()
  const latest = index?.generated_at || stamps[stamps.length - 1]

  return (
    <>
      <SectionHeader title="Evaluation overview"
        description="Results of the offline evaluations of the Basket Lane support agent: automated tests, a hand-labelled golden dataset, mutation testing and a behaviour-compatibility comparison. They describe the agent on synthetic data with mocked model answers, not its performance in production." />

      <div className="ev-grid ev-grid-4">
        <MetricCard label="Tests passed" icon={CheckCircle2}
          value={tests ? `${formatNumber(tests.passed)} / ${formatNumber(tests.total)}` : '—'}
          tone={!tests ? 'muted' : tests.failed || tests.error ? 'fail' : 'pass'}
          detail={tests ? `${tests.failed} failed · ${tests.skipped} skipped · ${tests.error} errors` : 'Report missing'} />
        <MetricCard label="Golden dataset" icon={ListChecks}
          value={golden ? `${golden.passed} / ${golden.total}` : '—'}
          tone={!golden ? 'muted' : golden.failed ? 'fail' : 'pass'}
          detail={golden ? `${formatPercent(percent(golden.passed, golden.total))} pass · ${golden.verified_expectations} expectations independently verified` : 'Report missing'} />
        <MetricCard label="Safety violations" icon={ShieldCheck}
          value={golden ? formatNumber(golden.safety_violation_cases) : '—'}
          tone={!golden ? 'muted' : golden.safety_violation_cases ? 'fail' : 'pass'}
          detail={golden ? `Golden cases with a violated safety check, of ${golden.total}` : 'Report missing'} />
        <MetricCard label="Mutation testing" icon={FlaskConical}
          value={mutation ? `${mutation.mutants_caught} / ${mutation.mutants} caught` : '—'}
          tone={!mutation ? 'muted' : mutation.mutants_caught === mutation.mutants && !mutation.real_agent_failures ? 'pass' : 'fail'}
          detail={mutation ? `Real agent: ${mutation.real_agent_failures} failures across ${mutation.test_files} test files` : 'Report missing'} />
        <MetricCard label="Compatibility comparisons" icon={GitCompareArrows}
          value={compat ? formatNumber(compat.conversations) : '—'}
          tone={compat ? 'neutral' : 'muted'}
          detail={compat ? `${formatNumber(compat.orders)} synthetic orders, old vs current default behaviour` : 'Report missing'} />
        <MetricCard label="Identical conversations"
          value={compat ? formatNumber(compat.identical) : '—'} tone={compat ? 'pass' : 'muted'}
          detail={compat ? `${formatPercent(percent(compat.identical, compat.conversations))} of comparisons` : 'Report missing'} />
        <MetricCard label="Unexpected behaviour changes"
          value={compat ? formatNumber(compat.unexpected_changes) : '—'}
          tone={!compat ? 'muted' : compat.unexpected_changes ? 'fail' : 'pass'}
          detail={compat
            ? `Of ${formatNumber(compatSplit.changed)} changed: ${formatNumber(compatSplit.explained)} previously explained (${formatNumber(compat.refund_intent_changes)} refund-intent, ${formatNumber(compat.approved_handoff_changes)} handoff explanations), ${formatNumber(compatSplit.approved)} explicitly approved custom changes`
            : 'Report missing'} />
        <MetricCard label="Latest evaluation run" icon={Clock} value={latest ? formatDateTime(latest) : '—'}
          tone={latest ? 'neutral' : 'muted'}
          detail={index ? `All reports regenerated with ${REGENERATE_ALL}` : 'Run the full generator to record one run'} />
      </div>

      <Panel title="Report status" subtitle="Each figure on this dashboard comes from one of these JSON files in eval/reports/.">
        <div className="ev-table-wrap">
          <table className="ev-table">
            <thead>
              <tr><th>Report</th><th>Status</th><th>Generated</th><th>Command</th></tr>
            </thead>
            <tbody>
              {Object.keys(REPORT_LABELS).map((kind) => {
                const entry = reports[kind]
                return (
                  <tr key={kind}>
                    <td>{REPORT_LABELS[kind]}</td>
                    <td>
                      {!entry || entry.status === 'missing' ? <Pill tone="muted">Missing</Pill>
                        : entry.status === 'invalid' ? <Pill tone="fail">Unreadable</Pill>
                          : entry.stale ? <Pill tone="warn">Stale</Pill> : <Pill tone="pass">Current</Pill>}
                    </td>
                    <td>{ok(entry) ? `${formatDateTime(entry.data.generated_at)} · ${formatAge(entry.age_hours)}` : '—'}</td>
                    <td><Command>{ok(entry) ? entry.data.command : REPORT_COMMANDS[kind]}</Command></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Panel>

      <div className="ev-grid ev-grid-2">
        <Panel title="What is measured">
          <ul className="ev-list">
            <li><strong>Test suite:</strong> every pytest test in tests/, including API tests and golden regressions.</li>
            <li><strong>Golden dataset:</strong> hand-labelled scenarios; each expected result is re-derived by an independent oracle before the agent is scored.</li>
            <li><strong>Mutation testing:</strong> four deliberately broken agents must be caught by the tests and the golden dataset.</li>
            <li><strong>Compatibility:</strong> the default <code>handle()</code> before and after the refund-confirmation change, on a synthetic store.</li>
          </ul>
        </Panel>
        <Panel title="Explore">
          <div className="ev-link-grid">
            {SECTIONS.filter((s) => s.id !== 'overview').map(({ id, label, icon: Icon }) => (
              <button key={id} className="ev-link-card" onClick={() => navigate(id)}>
                <Icon size={18} aria-hidden="true" /> {label}
              </button>
            ))}
          </div>
        </Panel>
      </div>
    </>
  )
}
