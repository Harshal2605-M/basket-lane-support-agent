import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter'
import './styles.css'
import App from './App.jsx'

// /evaluation is the separate, read-only evaluation dashboard. It is loaded only there, so the customer chat at /
// downloads none of it.
const EvaluationApp = lazy(() => import('./evaluation/EvaluationApp.jsx'))
const isEvaluation = /^\/evaluation(\/|$)/.test(window.location.pathname)

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {isEvaluation ? (
      <Suspense fallback={null}>
        <EvaluationApp />
      </Suspense>
    ) : (
      <App />
    )}
  </StrictMode>,
)
