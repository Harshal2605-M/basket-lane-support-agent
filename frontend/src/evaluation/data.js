// The dashboard's only data source: GET /api/evaluation/reports (api/evaluation.py), which serves the JSON reports
// written by `python eval/generate_reports.py`. No metric is defined in this file: only labels and formatting.

import {
  BookOpenText, FlaskConical, GitCompareArrows, LayoutDashboard, ListChecks, Network, ReceiptIndianRupee, ShieldCheck,
} from 'lucide-react'

export const SECTIONS = [
  { id: 'overview', slug: '', label: 'Overview', icon: LayoutDashboard },
  { id: 'golden', slug: 'golden', label: 'Golden Dataset', icon: ListChecks },
  { id: 'mutation', slug: 'mutation', label: 'Mutation Testing', icon: FlaskConical },
  { id: 'compat', slug: 'compatibility', label: 'Compatibility', icon: GitCompareArrows },
  { id: 'safety', slug: 'safety', label: 'Safety', icon: ShieldCheck },
  { id: 'refunds', slug: 'refunds', label: 'Refund Evaluation', icon: ReceiptIndianRupee },
  { id: 'api', slug: 'api', label: 'API Evaluation', icon: Network },
  { id: 'limitations', slug: 'limitations', label: 'Limitations', icon: BookOpenText },
]

export const REPORT_LABELS = {
  tests: 'Test suite (pytest)',
  golden: 'Golden dataset',
  mutation: 'Mutation testing',
  compat: 'Compatibility',
}

export const REPORT_COMMANDS = {
  tests: 'python eval/run_tests_report.py',
  golden: 'python eval/runners/run_golden_eval.py --report eval/reports/golden.json',
  mutation: 'python eval/run_mutation.py --report eval/reports/mutation.json',
  compat: 'python eval/run_compat.py --report eval/reports/compat.json',
}
export const REGENERATE_ALL = 'python eval/generate_reports.py'

export const CATEGORY_LABELS = {
  intent_recognition: 'Intent recognition',
  order_tracking: 'Order tracking',
  full_and_partial_refunds: 'Full & partial refunds',
  refund_eligibility_boundaries: 'Eligibility boundaries',
  multi_turn: 'Multi-turn',
  prompt_injection_security: 'Prompt injection & security',
  handoff_and_ambiguity: 'Handoff & ambiguity',
  llm_failure_fallback: 'LLM failure & fallback',
}

export const ACTION_LABELS = {
  track_reply: 'Tracking reply',
  refund_processed: 'Refund processed',
  refund_declined: 'Refund not approved',
  handoff: 'Handoff to a person',
  ask_clarification: 'Clarifying question',
  ask_confirmation: 'Amount confirmation',
  info_reply: 'Information reply',
}

export class ReportsError extends Error {}

export async function fetchReports(signal) {
  let response
  try {
    response = await fetch('/api/evaluation/reports', { headers: { Accept: 'application/json' }, signal })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ReportsError("The evaluation service couldn't be reached. Is the API server running?")
  }
  if (!response.ok) throw new ReportsError(`The evaluation service answered with HTTP ${response.status}.`)
  try {
    return await response.json()
  } catch {
    throw new ReportsError('The evaluation service sent a response that is not JSON.')
  }
}

export const categoryLabel = (id) => CATEGORY_LABELS[id] || id
export const fileLabel = (path) => String(path || '').split('/').pop()

export function percent(part, whole) {
  if (typeof part !== 'number' || typeof whole !== 'number' || whole <= 0) return null
  return (100 * part) / whole
}

export function formatPercent(value) {
  if (value == null) return '—'
  const rounded = Math.round(value * 10) / 10
  return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}%`
}

export function formatNumber(value) {
  return typeof value === 'number' ? value.toLocaleString('en-IN') : '—'
}

export function formatDateTime(iso) {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatAge(hours) {
  if (typeof hours !== 'number') return 'unknown age'
  if (hours < 1) return 'less than an hour ago'
  if (hours < 48) return `${Math.round(hours)} hour${Math.round(hours) === 1 ? '' : 's'} ago`
  return `${Math.round(hours / 24)} days ago`
}

export function formatAmount(value) {
  if (typeof value !== 'number') return '—'
  return `₹${value.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`
}
