import { Info } from 'lucide-react'
import { Panel, Pill, SectionHeader } from '../components.jsx'

const SCOPE = [
  ['Model answers are mocked', 'Every offline evaluation replaces the language model with fixed answers (or "no model"). How a live model labels real customer messages is not measured.'],
  ['No production traffic', 'No real customer conversations have been evaluated. All figures come from synthetic stores and hand-written scenarios.'],
  ['No customer-satisfaction data', 'There is no CSAT, resolution-time or escalation-rate data, and none is shown or estimated here.'],
  ['Reply quality is not fully measured', 'Tests check required and forbidden phrases, tool calls and safety properties, not tone, helpfulness or grammar.'],
  ['Offline figures are not production performance', 'Pass rates describe these scenarios on this code. They are not accuracy estimates for live use.'],
]

const KNOWN = [
  ['Default mode keeps no refund history', 'Graded callers run handle() without earlier refunds, so "thanks!" after a refund in default mode leads to a new approval request; a person must reject the duplicate. The web app passes its own refund records and avoids this (golden case GD-REF-018).'],
  ['Refund history is kept in memory', 'Restarting the API server forgets earlier refunds and the reference mapping. References stay unique, but the agent no longer knows about earlier refunds.'],
  ['Handoff ticket numbers can repeat across web turns', 'Refund references were made unique; ticket numbers were not.'],
  ['One signed-in customer per server, no login, no rate limiting', 'The web app is a demonstration.'],
  ['No automated frontend tests', 'The chat and this dashboard are checked by building and opening them, not by browser tests; one browser engine was checked.'],
  ['Text-reading gaps', 'Devanagari or spaced-out injection text, "when will I get my refund", amounts in words and dash ranges are documented gaps.'],
  ['"Where are my refunds"', 'Read as a new refund request rather than a refund-status question; approval is still required.'],
]

export default function Limitations({ reports }) {
  const notEvaluated = reports.golden?.status === 'ok' ? reports.golden.data.not_evaluated : null
  return (
    <>
      <SectionHeader title="Limitations and research notes"
        description="What these evaluations do not show. Known weaknesses are listed so the results are read for what they are; most are documented in EVALUATION.md (Limitations)." />

      <Panel title="Scope of the evidence">
        <ul className="ev-defs ev-defs-grid">
          {SCOPE.map(([title, text]) => (
            <li key={title}>
              <div className="ev-defs-head"><strong>{title}</strong><Pill tone="warn">Not measured</Pill></div>
              <p>{text}</p>
            </li>
          ))}
        </ul>
      </Panel>

      <div className="ev-grid ev-grid-2">
        <Panel title="Known limitations">
          <ul className="ev-defs">
            {KNOWN.map(([title, text]) => (
              <li key={title}><strong>{title}</strong><p>{text}</p></li>
            ))}
          </ul>
        </Panel>
        <Panel title="Not evaluated automatically by the golden runner" subtitle="As stated in the golden report itself">
          {notEvaluated ? (
            <ul className="ev-list">{notEvaluated.map((t) => <li key={t}>{t}</li>)}</ul>
          ) : (
            <p className="ev-faint">The golden report is missing.</p>
          )}
          <div className="ev-callout">
            <Info size={16} aria-hidden="true" />
            <p>How the evaluations were designed, and why rules decide refunds while the model only labels intent, is
              described in RESEARCH.md and EVALUATION.md in the repository.</p>
          </div>
        </Panel>
      </div>
    </>
  )
}
