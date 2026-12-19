import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import LiveExecution from './pages/LiveExecution'
import NewEvaluation from './pages/NewEvaluation'
import NewTask from './pages/NewTask'
import ReportPage from './pages/Report'
import TaskResult from './pages/TaskResult'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/evaluations/new" element={<NewEvaluation />} />
          <Route path="/evaluations/:evaluationId/run" element={<LiveExecution />} />
          <Route path="/evaluations/:evaluationId/report" element={<ReportPage />} />
          <Route path="/tasks/new" element={<NewTask />} />
          <Route path="/tasks/:executionId/run" element={<LiveExecution />} />
          <Route path="/tasks/:executionId/result" element={<TaskResult />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
