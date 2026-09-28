import React, {
  useEffect,
  useState,
} from 'react'
import DashboardPage from './pages/DashboardPage'
import SettingsPage from './pages/SettingsPage'

function getPageFromPath() {
  const path = window.location.pathname
    .replace(/\/+$/, '')
    .toLowerCase()

  return path === '/settings'
    ? 'settings'
    : 'dashboard'
}

export default function App() {
  const [page, setPage] = useState(
    () => getPageFromPath()
  )

  useEffect(() => {
    const handlePopState = () => {
      setPage(getPageFromPath())
    }

    window.addEventListener(
      'popstate',
      handlePopState
    )

    return () => {
      window.removeEventListener(
        'popstate',
        handlePopState
      )
    }
  }, [])

  function navigateTo(nextPage) {
    const normalizedPage =
      nextPage === 'settings'
        ? 'settings'
        : 'dashboard'

    const nextPath =
      normalizedPage === 'settings'
        ? '/settings'
        : '/'

    if (
      window.location.pathname !== nextPath
    ) {
      window.history.pushState(
        null,
        '',
        nextPath
      )
    }

    setPage(normalizedPage)
  }

  if (page === 'settings') {
    return (
      <SettingsPage
        goBack={() => navigateTo('dashboard')}
      />
    )
  }

  return (
    <DashboardPage
      goSettings={() => navigateTo('settings')}
    />
  )
}