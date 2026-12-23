import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { Broken, Shell } from './app/shell'
import { Home } from './features/home'
import { client } from './lib/data'
import { connect } from './lib/live'
import './styles/base.css'
import './styles/ui.css'
import './styles/shell.css'
import './styles/features.css'

/** Cada sección se descarga la primera vez que se abre. */
const page = (load: () => Promise<Record<string, any>>, name: string) => async () => ({ Component: (await load())[name] })
const projects = () => import('./features/projects')

const router = createBrowserRouter([
  {
    Component: Shell,
    ErrorBoundary: Broken,
    HydrateFallback: () => null,
    children: [
      { index: true, Component: Home },
      { path: 'chat/:id?', lazy: page(() => import('./features/chat'), 'Chat') },
      { path: 'agents/:id?', lazy: page(() => import('./features/agents'), 'Agents') },
      { path: 'projects', lazy: page(projects, 'Projects') },
      { path: 'projects/:id', lazy: page(projects, 'ProjectPage') },
      { path: 'automation', lazy: page(() => import('./features/automation'), 'Automation') },
      { path: 'automation/:id', lazy: page(() => import('./features/flow-builder'), 'Builder') },
      { path: 'knowledge', lazy: page(() => import('./features/knowledge'), 'Knowledge') },
      { path: 'activity', lazy: page(() => import('./features/activity'), 'ActivityPage') },
      { path: 'activity/:id', lazy: page(() => import('./features/run'), 'RunPage') },
      { path: 'settings', lazy: page(() => import('./features/settings'), 'SettingsPage') },
      { path: '*', lazy: page(() => import('./app/shell'), 'NotFound') },
    ],
  },
])

connect()
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
