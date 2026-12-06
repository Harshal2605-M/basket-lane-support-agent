import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter'
import './styles.css'
import App from './App.jsx'

// /evaluation is the separate, read-only evaluation dashboard. It is loaded only there, so the customer chat at /
// downloads none of it.
const EvaluationApp = lazy(() => import('./evaluation/EvaluationApp.jsx'))
// /approvals is the staff approval desk (passcode protected on the server). Also loaded only there.
const ApprovalDesk = lazy(() => import('./approvals/ApprovalDesk.jsx'))
const path = window.location.pathname
const isEvaluation = /^\/evaluation(\/|$)/.test(path)
const isApprovals = /^\/approvals\/?$/.test(path)
const Page = isEvaluation ? EvaluationApp : isApprovals ? ApprovalDesk : null

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {Page ? (
      <Suspense fallback={null}>
        <Page />
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>,
)
