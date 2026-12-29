import { lazy, Suspense } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'

import { Shell } from './components/Shell'
import { Empty, Failure, Loading } from './components/ui'
import { useMe } from './lib/api'
import { LiveProvider } from './lib/live'
import Landing from './pages/Landing'
import Login from './pages/Login'

const Overview = lazy(() => import('./pages/Overview'))
const Missions = lazy(() => import('./pages/Missions'))
const Archives = lazy(() => import('./pages/Archives'))
const MissionPage = lazy(() => import('./pages/Mission'))
const NetworkPage = lazy(() => import('./pages/Network'))
const AgentPage = lazy(() => import('./pages/Agent'))
const Marketplace = lazy(() => import('./pages/Marketplace'))
const MemoryPage = lazy(() => import('./pages/Memory'))
const Tools = lazy(() => import('./pages/Tools'))
const Observatory = lazy(() => import('./pages/Observatory'))
const Lab = lazy(() => import('./pages/Verification'))
const Settings = lazy(() => import('./pages/Settings'))

function Private() {
  const me = useMe()
  const loc = useLocation()
  if (me.isPending) return <Loading />
  if (me.error) return <div className="mx-auto max-w-lg p-8"><Failure error={me.error} retry={() => me.refetch()} /></div>
  if (!me.data) return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  return (
    <LiveProvider key={me.data.id}>
      <Shell user={me.data}>
        <Suspense fallback={<Loading />}>
          <Routes>
            <Route index element={<Overview />} />
            <Route path="missions" element={<Missions />} />
            <Route path="missions/:id" element={<MissionPage />} />
            <Route path="network" element={<NetworkPage />} />
            <Route path="agents/:id" element={<AgentPage />} />
            <Route path="marketplace" element={<Marketplace />} />
            <Route path="memory" element={<MemoryPage />} />
            <Route path="tools" element={<Tools />} />
            <Route path="observatory" element={<Observatory />} />
            <Route path="verification" element={<Lab />} />
            <Route path="archives" element={<Archives />} />
            <Route path="settings" element={<Settings user={me.data} />} />
            <Route path="*" element={<Lost />} />
          </Routes>
        </Suspense>
      </Shell>
    </LiveProvider>
  )
}

const Lost = () => <Empty title="This page does not exist" action={<Link className="text-cyan underline" to="/app">Go to the overview</Link>} />

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/login" element={<Login />} />
      <Route path="/app/*" element={<Private />} />
      <Route path="*" element={<Lost />} />
    </Routes>
  )
}
