import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import LiveExecution from './pages/LiveExecution'
import NewEvaluation from './pages/NewEvaluation'
import ReportPage from './pages/Report'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/evaluations/new" element={<NewEvaluation />} />
          <Route path="/evaluations/:evaluationId/run" element={<LiveExecution />} />
          <Route path="/evaluations/:evaluationId/report" element={<ReportPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
