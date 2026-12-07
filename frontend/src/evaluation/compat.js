// The compatibility comparison's five outcome categories, read from eval/reports/compat.json (written by
// eval/run_compat.py). Every number comes from the report's summary; this file only groups and adds them up, so the
// overview and the compatibility section show the same figures.

export const COMPAT_GROUPS = {
  identical: 'Identical',
  explained: 'Previously explained change',
  approved: 'Explicitly approved custom change',
  unexpected: 'Unexpected change',
}

// The colour keys refer to COLORS in components.jsx.
export function compatCategories(summary) {
  const s = summary || {}
  return [
    { id: 'identical', group: 'identical', name: 'Identical', value: s.identical, color: 'pass' },
    { id: 'refund_intent', group: 'explained', name: 'Refund-intent change', value: s.refund_intent_changes,
      color: 'navy' },
    { id: 'handoff', group: 'explained', name: 'Handoff explanation', value: s.approved_handoff_changes,
      color: 'blue' },
    // Reports written before the approved list existed have no such field: there were none.
    { id: 'approved_custom', group: 'approved', name: 'Approved custom change', value: s.approved_custom_changes ?? 0,
      color: 'teal' },
    { id: 'unexpected', group: 'unexpected', name: 'Unexpected change', value: s.unexpected_changes, color: 'fail' },
  ]
}

const num = (v) => (typeof v === 'number' ? v : 0)

// How the categories add up: they must cover every conversation compared exactly once, and every changed one.
export function compatReconciliation(summary) {
  const s = summary || {}
  const categories = compatCategories(s)
  const total = categories.reduce((sum, c) => sum + num(c.value), 0)
  const changed = total - num(s.identical)
  const explained = num(s.refund_intent_changes) + num(s.approved_handoff_changes)
  const approved = num(s.approved_custom_changes)
  return {
    categories,
    total,
    changed,
    explained,
    approved,
    unexpected: num(s.unexpected_changes),
    reconciles: total === s.conversations && (s.different == null || changed === s.different),
  }
}

// Tool calls may differ only in refund-intent changes and explicitly approved custom changes: the evaluator
// classifies any other tool-call difference as unexpected. So with no unexpected change, every tool-call
// difference is one of those two.
export function compatToolCalls(summary) {
  const s = summary || {}
  const allowed = num(s.refund_intent_changes) + num(s.approved_custom_changes)
  const explained = num(s.unexpected_changes) === 0
  return {
    differences: s.tool_call_differences,
    explained,
    // Equal when every refund-intent and approved custom change also changed the tool calls.
    exactSplit: explained && num(s.tool_call_differences) === allowed,
  }
}
