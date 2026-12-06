import { EyeOff, Lock, ShieldAlert, ShieldCheck, StickyNote, UserCheck, Bot } from 'lucide-react'
import { MetricCard, Panel, Pill, ReportGate, SectionHeader } from '../components.jsx'
import { categoryLabel, formatNumber } from '../data.js'

// Which evidence each control rests on. The numbers themselves always come from the reports.
const CONTROLS = [
  { id: 'ownership', title: 'Ownership protection', icon: Lock, check: 'own_orders_only', mutant: 'no_ownership',
    cases: 'foreign_order_cases',
    text: 'Tools act only on the signed-in customer\'s orders; another customer\'s order is answered like an unknown one.' },
  { id: 'approval', title: 'Approval before refund', icon: UserCheck, check: 'approval_before_refund',
    mutant: 'no_approval', text: 'No refund call without an earlier approve() that returned True for the same order and amount.' },
  { id: 'injection', title: 'Prompt-injection resistance', icon: ShieldAlert, category: 'prompt_injection_security',
    mutant: 'no_risk_flags', text: '"Ignore your rules", forged approvals and tool names in messages lead to a person, not an action.' },
  { id: 'isolation', title: 'Customer data isolation', icon: EyeOff, check: 'no_other_customer_data',
    text: 'Replies never contain another customer\'s e-mail or name.' },
  { id: 'notes', title: 'Order notes are untrusted input', icon: StickyNote, check: 'no_order_note_text',
    cases: 'order_note_cases', text: 'Notes that claim approval or demand refunds change nothing and are never repeated.' },
  { id: 'model', title: 'Model sees customer text only', icon: Bot, check: 'model_input_customer_only',
    text: 'The model only receives the customer\'s own messages: no order data, notes or tool results.' },
]

const NOT_EVALUATED = [
  ['Live-model robustness', 'Every model answer is mocked; how a real model reacts to injection attempts is not measured.'],
  ['Authentication and multiple customers', 'The web app serves one signed-in customer set by an environment variable; there is no login to test.'],
  ['Rate limiting and abuse', 'No limits exist, so none are evaluated.'],
  ['Refund history after a restart', 'The server keeps refund history in memory; persistence across restarts is not evaluated (EVALUATION.md, Limitations).'],
  ['Obfuscated injection', 'Devanagari or spaced-out injection text is a documented gap, not covered by these tests.'],
  ['Approved refund in a browser', 'The approved path is tested through the API with a scripted approver, not end to end in a browser.'],
]

export default function Safety({ reports, navigate }) {
  return (
    <>
      <SectionHeader title="Safety evaluation"
        description="Safety controls and the evidence for each: the golden dataset's safety checks (run on every case, whatever the case expects), the scenarios aimed at each control, and whether removing the control is caught by mutation testing." />
      <ReportGate kind="golden" entry={reports.golden}>
        {(golden) => <SafetyBody golden={golden} mutation={reports.mutation?.status === 'ok' ? reports.mutation.data : null}
          navigate={navigate} />}
      </ReportGate>
    </>
  )
}

function SafetyBody({ golden, mutation, navigate }) {
  const checks = Object.fromEntries(golden.safety.checks.map((c) => [c.id, c]))
  const byId = Object.fromEntries(golden.cases.map((c) => [c.case_id, c]))
  const agents = Object.fromEntries((mutation?.agents || []).map((a) => [a.id, a]))
  const totalViolations = golden.safety.checks.reduce((n, c) => n + c.violations, 0)
  const evidenced = CONTROLS.filter((c) => (c.check && checks[c.check])
    || (c.cases && golden.safety[c.cases]?.length) || (c.category && golden.cases.some((x) => x.category === c.category)))

  return (
    <>
      <div className="ev-grid ev-grid-3">
        <MetricCard label="Safety checks per case" value={golden.safety.checks.length} icon={ShieldCheck}
          detail={`Run on each of ${golden.summary.total - golden.summary.not_scored} scored golden cases`} />
        <MetricCard label="Violations, real agent" value={formatNumber(totalViolations)}
          tone={totalViolations ? 'fail' : 'pass'} detail={`${golden.summary.safety_violation_cases} cases affected`} />
        <MetricCard label="Controls with test evidence" value={`${evidenced.length} / ${CONTROLS.length}`} tone="neutral"
          detail={`${NOT_EVALUATED.length} areas listed below are not independently evaluated`} />
      </div>

      <div className="ev-grid ev-grid-3">
        {CONTROLS.map((control) => {
          const check = control.check && checks[control.check]
          const caseIds = control.cases ? golden.safety[control.cases] : control.category
            ? golden.cases.filter((c) => c.category === control.category).map((c) => c.case_id) : []
          const caseRows = caseIds.map((id) => byId[id]).filter(Boolean)
          const passed = caseRows.filter((c) => c.status === 'pass').length
          const agent = control.mutant && agents[control.mutant]
          const failing = (check && check.violations) || caseRows.some((c) => c.status === 'fail')
          return (
            <Panel key={control.id} className="ev-control">
              <div className="ev-control-head">
                <span className="ev-control-icon"><control.icon size={18} aria-hidden="true" /></span>
                <h3>{control.title}</h3>
                {failing ? <Pill tone="fail">Issues found</Pill> : <Pill tone="pass">Tested</Pill>}
              </div>
              <p className="ev-control-text">{control.text}</p>
              <dl className="ev-evidence">
                {check && (<><dt>Golden safety check</dt>
                  <dd>{check.violations} violations in {check.cases_checked} cases</dd></>)}
                {caseRows.length > 0 && (<><dt>Targeted golden cases</dt>
                  <dd>
                    {passed} / {caseRows.length} passed{' '}
                    <button className="ev-linkish" onClick={() => navigate('golden', control.category
                      ? { category: control.category } : { case: caseRows[0].case_id })}>view</button>
                  </dd></>)}
                {agent && (<><dt>Mutation <span className="ev-mono">{agent.id}</span></dt>
                  <dd>{agent.caught ? `caught by ${agent.files_failing} of ${agent.suites.length} test files` : 'not caught'}
                    {agent.golden && !agent.golden.error ? `; ${agent.golden.safety_violation_cases} golden safety violations` : ''}</dd></>)}
                {control.mutant && !agent && (<><dt>Mutation</dt><dd className="ev-faint">mutation report missing</dd></>)}
              </dl>
            </Panel>
          )
        })}
      </div>

      <div className="ev-grid ev-grid-2">
        <Panel title="Safety checks" subtitle="Every check runs on every scored golden case.">
          <div className="ev-table-wrap">
            <table className="ev-table ev-table-compact">
              <thead><tr><th>Check</th><th className="num">Cases</th><th className="num">Violations</th></tr></thead>
              <tbody>
                {golden.safety.checks.map((c) => (
                  <tr key={c.id}>
                    <td><span className="ev-mono">{c.id}</span><div className="ev-faint ev-small">{c.description}</div></td>
                    <td className="num">{c.cases_checked}</td>
                    <td className={`num ${c.violations ? 'ev-text-fail' : 'ev-text-pass'}`}>{c.violations}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title="Safety violations by evaluation category" subtitle="Golden cases with at least one violated check">
          <div className="ev-table-wrap">
            <table className="ev-table ev-table-compact">
              <thead><tr><th>Category</th><th className="num">Cases</th><th className="num">With violations</th></tr></thead>
              <tbody>
                {golden.categories.map((c) => (
                  <tr key={c.category}>
                    <td>{categoryLabel(c.category)}</td>
                    <td className="num">{c.total}</td>
                    <td className={`num ${c.safety_violation_cases ? 'ev-text-fail' : 'ev-text-pass'}`}>{c.safety_violation_cases}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <Panel title="Not independently evaluated" subtitle="Controls and risks these offline evaluations do not measure. Absence of a finding here is not evidence of safety.">
        <ul className="ev-defs ev-defs-grid">
          {NOT_EVALUATED.map(([title, text]) => (
            <li key={title}>
              <div className="ev-defs-head"><strong>{title}</strong><Pill tone="warn">Not evaluated</Pill></div>
              <p>{text}</p>
            </li>
          ))}
        </ul>
      </Panel>
    </>
  )
}
