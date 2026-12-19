import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './auth/AuthContext'
import RequireAuth from './auth/RequireAuth'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import LiveExecution from './pages/LiveExecution'
import NewEvaluation from './pages/NewEvaluation'
import NewTask from './pages/NewTask'
import ReportPage from './pages/Report'
import SettingsPage from './pages/Settings'
import SignIn from './pages/SignIn'
import TaskHistory from './pages/TaskHistory'
import TaskResult from './pages/TaskResult'
import TaskTemplates from './pages/TaskTemplates'

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/signin" element={<SignIn />} />
          <Route
            element={
              <RequireAuth>
                <Layout />
              </RequireAuth>
            }
          >
            <Route path="/" element={<Dashboard />} />
            <Route path="/evaluations/new" element={<NewEvaluation />} />
            <Route path="/evaluations/:evaluationId/run" element={<LiveExecution />} />
            <Route path="/evaluations/:evaluationId/report" element={<ReportPage />} />
            <Route path="/tasks/new" element={<NewTask />} />
            <Route path="/tasks/history" element={<TaskHistory />} />
            <Route path="/tasks/:executionId/run" element={<LiveExecution />} />
            <Route path="/tasks/:executionId/result" element={<TaskResult />} />
            <Route path="/templates" element={<TaskTemplates />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  )
}
