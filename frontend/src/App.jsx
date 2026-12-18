import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Check, Clock3, Mail, Search, ShieldCheck } from 'lucide-react'
import { EventType, InteractionStatus } from '@azure/msal-browser'
import { useIsAuthenticated, useMsal } from '@azure/msal-react'
import Navbar from './components/Navbar.jsx'
import Sidebar from './components/Sidebar.jsx'
import KpiStrip from './components/KpiStrip.jsx'
import MailboxGrid from './components/MailboxGrid.jsx'
import MailboxDetail from './components/MailboxDetail.jsx'
import AttentionTable from './components/AttentionTable.jsx'
import TvDisplayView from './components/TvDisplayView.jsx'
import AuditHistoryView from './components/AuditHistoryView.jsx'
import SignInScreen from './components/SignInScreen.jsx'
import { acknowledgeDelivery, getDashboard, getDeliveries, getHistory, reopenDelivery } from './api/mailMonitor.js'
import { apiTokenRequest, loginRequest } from './auth/entra.js'
import { getLocalAccount, localAuthEnabled, signInLocal, signOutLocal } from './auth/local.js'

const initialClientTime = Date.now()
const timestamp = (value) => new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

function AdminView({ mailboxes, connectedCount }) {
  const [query, setQuery] = useState('')
  const visible = mailboxes.filter((mailbox) => `${mailbox.name} ${mailbox.email} ${mailbox.category}`.toLowerCase().includes(query.toLowerCase()))
  const defaultSla = mailboxes.length ? Math.round(mailboxes[0].ackSlaSeconds / 60) : null

  return <section className="admin-view">
    <div className="page-intro"><div><span className="eyebrow">SYSTEM CONFIGURATION</span><h1>Administration</h1><p>Mailbox inventory and current policy. Configuration changes are not enabled.</p></div></div>
    <div className="admin-settings-grid">
      <article className="panel setting-card"><div className="setting-icon"><Clock3 size={18} /></div><div className="setting-heading"><h2>Acknowledgement SLA</h2><p>Configured per source mailbox after policy approval.</p></div><div className="sla-setting-value"><b>{defaultSla ?? '—'}</b><span>{defaultSla ? 'minutes' : 'not set'}</span></div><div className="setting-foot setting-foot-warning"><span className="setting-warning-dot" /> No source mailbox policy configured <span className="setting-foot-copy">Due time is stored for each delivery</span></div></article>
      <article className="panel setting-card"><div className="setting-icon green"><ShieldCheck size={18} /></div><div className="setting-heading"><h2>Mailbox connectivity</h2><p>Health reflects the most recent successful Graph folder sync.</p></div><div className="connection-setting"><b>{connectedCount} / {mailboxes.length}</b><span>Sources</span></div><div className="setting-foot setting-foot-warning"><span className="setting-warning-dot" /> Configure only approved mailbox scopes <span className="setting-foot-copy">Onboarding is managed outside this view</span></div></article>
    </div>
    <section className="panel admin-mailboxes"><div className="panel-heading attention-heading"><div><h2>Monitored source mailbox inventory</h2><p>{mailboxes.length} configured source mailboxes</p></div><label className="history-search"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search mailboxes" /></label></div>
      <div className="table-scroll"><table className="attention-table admin-table"><thead><tr><th>Mailbox</th><th>Email address</th><th>Category</th><th>Connection</th><th>Acknowledgement SLA</th></tr></thead><tbody>
        {visible.map((mailbox) => <tr key={mailbox.id}><td><span className="admin-mailbox-name"><span className="admin-mail-icon"><Mail size={14} /></span>{mailbox.name}</span></td><td>{mailbox.email}</td><td><span className="category-tag">{mailbox.category}</span></td><td><span className={`health-state ${mailbox.healthStatus === 'healthy' ? 'healthy' : 'warning'}`}><span className="setting-warning-dot" /> {mailbox.healthStatus === 'healthy' ? 'Connected' : mailbox.healthStatus === 'error' ? 'Sync error' : 'Graph not configured'}</span></td><td><span className="policy-label"><Clock3 size={13} /> {Math.round(mailbox.ackSlaSeconds / 60)} min</span></td></tr>)}
      </tbody></table>{visible.length === 0 && <div className="table-empty"><b>{mailboxes.length ? 'No matching mailboxes' : 'No source mailboxes configured'}</b></div>}</div>
      <div className="table-footer"><span>Showing <b>{visible.length}</b> of {mailboxes.length} mailboxes</span><span>Mailbox onboarding and policy editing are not enabled</span></div>
    </section>
  </section>
}

function OutlookFallback({ email, onClose }) {
  useEffect(() => {
    const closeOnEscape = (event) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [onClose])

  if (!email) return null
  return <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <section className="email-modal" role="dialog" aria-modal="true" aria-labelledby="outlook-modal-title">
      <header className="modal-header"><div><span className="eyebrow">OUTLOOK SEARCH DETAILS</span><h2 id="outlook-modal-title">No Outlook link is available</h2></div><button className="modal-close" onClick={onClose} aria-label="Close details">×</button></header>
      <div className="outlook-fallback-note">Search for this message in Outlook using the exact details below. Opening or replying to it does not acknowledge it; acknowledge it explicitly in the portal after review.</div>
      <div className="modal-message-meta"><div><span>Mailbox</span><b>{email.mailboxName}</b><small>{email.mailboxEmail}</small></div><div><span>From</span><b>{email.senderName}</b><small>{email.senderAddress}</small></div><div><span>Subject</span><b>{email.subject}</b></div><div><span>Received</span><b>{new Date(email.receivedAt).toLocaleString()}</b></div></div>
      <footer className="modal-footer"><span><Clock3 size={14} /> No message body or attachment is stored in this portal.</span><button className="export-button" onClick={onClose}>Close</button></footer>
    </section>
  </div>
}

function MonitorApp({ account, onSignOut }) {
  const [dashboard, setDashboard] = useState(null)
  const [emails, setEmails] = useState([])
  const [detailEmails, setDetailEmails] = useState([])
  const [history, setHistory] = useState([])
  const [nextCursor, setNextCursor] = useState(null)
  const [acknowledgingIds, setAcknowledgingIds] = useState([])
  const [activeView, setActiveView] = useState('dashboard')
  const [selectedId, setSelectedId] = useState('')
  const [now, setNow] = useState(initialClientTime)
  const serverOffset = useRef(0)
  const [lastUpdated, setLastUpdated] = useState('')
  const [previewEmail, setPreviewEmail] = useState(null)
  const [toast, setToast] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)

  const loadSnapshot = useCallback(async ({ quiet = false } = {}) => {
    if (quiet) setRefreshing(true)
    try {
      const nextDashboard = await getDashboard()
      const [deliveryPage, historyPage] = await Promise.all([
        nextDashboard.permissions?.canViewMail
          ? getDeliveries({ status: 'pending', limit: '50' })
          : Promise.resolve({ items: [], nextCursor: null }),
        nextDashboard.permissions?.canViewHistory
          ? getHistory()
          : Promise.resolve({ items: [] }),
      ])
      setSelectedId((current) =>
        current && nextDashboard.mailboxes.some((mailbox) => mailbox.id === current)
          ? current
          : nextDashboard.mailboxes[0]?.id ?? '',
      )
      setDashboard(nextDashboard)
      setEmails(deliveryPage.items)
      setNextCursor(deliveryPage.nextCursor)
      setHistory(historyPage.items)
      const serverTime = Date.parse(nextDashboard.serverTime)
      serverOffset.current = serverTime - Date.now()
      setNow(serverTime)
      setLastUpdated(timestamp(nextDashboard.serverTime))
      setError('')
      return true
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Unable to load monitor data.')
      return false
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    const initialLoad = window.setTimeout(() => loadSnapshot(), 0)
    const poller = window.setInterval(() => loadSnapshot({ quiet: true }), 5000)
    const clock = window.setInterval(() => setNow(Date.now() + serverOffset.current), 1000)
    return () => {
      window.clearTimeout(initialLoad)
      window.clearInterval(poller)
      window.clearInterval(clock)
    }
  }, [loadSnapshot])

  const dashboardVersion = dashboard?.serverTime
  const mailboxPermissions = dashboard?.permissions?.mailboxes ?? {}

  useEffect(() => {
    if (!selectedId || !dashboardVersion || !dashboard?.permissions?.canViewMail) return undefined
    let active = true
    getDeliveries({ status: 'pending', mailboxId: selectedId, limit: '100' })
      .then((page) => {
        if (active) setDetailEmails(page.items)
      })
      .catch((requestError) => {
        if (active) setError(requestError instanceof Error ? requestError.message : 'Unable to load mailbox deliveries.')
      })
    return () => { active = false }
  }, [selectedId, dashboardVersion, dashboard?.permissions?.canViewMail])

  useEffect(() => {
    if (!toast) return undefined
    const timer = window.setTimeout(() => setToast(''), 3000)
    return () => window.clearTimeout(timer)
  }, [toast])

  const mailboxLookup = useMemo(() => Object.fromEntries((dashboard?.mailboxes ?? []).map((mailbox) => [mailbox.id, mailbox])), [dashboard])
  const selectedMailbox = mailboxLookup[selectedId] ?? dashboard?.mailboxes?.[0]
  const stats = dashboard ? {
    totalMailboxes: dashboard.totalMailboxes,
    receivedToday: dashboard.receivedToday,
    pending: dashboard.pendingCount,
    overdue: dashboard.overdueCount,
    mailboxesPending: dashboard.mailboxesPendingCount,
    connected: dashboard.connectedMailboxes,
  } : null

  const acknowledge = async (email) => {
    if (acknowledgingIds.includes(email.id)) return
    if (!window.confirm('Acknowledgement means you have reviewed this email and accept awareness of it. Continue?')) return
    setAcknowledgingIds((current) => [...current, email.id])
    try {
      const updated = await acknowledgeDelivery(email)
      setToast(`Acknowledged by ${updated.acknowledgedBy}`)
      await loadSnapshot({ quiet: true })
    } catch (requestError) {
      setToast(requestError instanceof Error ? requestError.message : 'Acknowledgement failed.')
      await loadSnapshot({ quiet: true })
    } finally {
      setAcknowledgingIds((current) => current.filter((id) => id !== email.id))
    }
  }

  const reopen = async (entry) => {
    const reason = window.prompt('Enter a reason for reopening this acknowledged delivery:')
    if (reason === null) return
    try {
      await reopenDelivery(entry, reason)
      setToast('Delivery reopened; the original SLA due time is unchanged.')
      await loadSnapshot({ quiet: true })
    } catch (requestError) {
      setToast(requestError instanceof Error ? requestError.message : 'Reopen failed.')
      await loadSnapshot({ quiet: true })
    }
  }

  const refresh = async () => {
    const refreshed = await loadSnapshot({ quiet: true })
    setToast(refreshed ? 'Dashboard refreshed' : 'Refresh failed; showing the last server snapshot.')
  }

  const loadMore = async () => {
    if (!nextCursor) return
    try {
      const page = await getDeliveries({ status: 'pending', limit: '50', cursor: nextCursor })
      setEmails((current) => [...current, ...page.items])
      setNextCursor(page.nextCursor)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Unable to load more pending deliveries.')
    }
  }

  const openOutlook = (email) => {
    if (email.outlookUrl) {
      window.open(email.outlookUrl, '_blank', 'noopener,noreferrer')
      return
    }
    setPreviewEmail(email)
  }

  if (activeView === 'tv' && dashboard) {
    return <TvDisplayView mailboxes={dashboard.mailboxes} summary={stats} aggregateOnly={dashboard.permissions?.aggregateOnly} now={now} sourceMode={dashboard.sourceMode} onExit={() => setActiveView('dashboard')} />
  }

  const pageTitles = {
    dashboard: ['Operations dashboard', 'Mailbox acknowledgement status · server-polled every 5 seconds'],
    pending: ['Pending emails', 'Every unacknowledged delivery, ordered by SLA risk'],
    mailboxes: ['Mailbox view', 'Select a shared inbox to inspect its current status'],
  }

  return <div className="app-shell">
    <Navbar lastUpdated={lastUpdated} overdueCount={dashboard?.overdueCount ?? 0} connectedCount={dashboard?.connectedMailboxes ?? 0} totalMailboxes={dashboard?.totalMailboxes ?? 0} sourceMode={dashboard?.sourceMode ?? 'unavailable'} onRefresh={refresh} refreshing={refreshing} userName={account.name || account.username} userEmail={account.username} onSignOut={onSignOut} />
    <div className="app-body">
      <Sidebar activeView={activeView} onNavigate={setActiveView} pendingCount={dashboard?.pendingCount ?? 0} overdueCount={dashboard?.overdueCount ?? 0} connectedCount={dashboard?.connectedMailboxes ?? 0} totalMailboxes={dashboard?.totalMailboxes ?? 0} sourceMode={dashboard?.sourceMode} permissions={dashboard?.permissions} />
      <main className="main-content">
        <div className="main-inner">
          {error && <div className="api-error" role="alert"><b>Monitor API unavailable or stale</b><span>{error}</span><button onClick={refresh}>Retry</button></div>}
          {loading && !dashboard ? <div className="loading-panel"><span className="loading-spinner" /> Loading mailbox data from the Python API…</div> : !dashboard ? <div className="loading-panel loading-error"><b>No monitor data available</b><span>Start the Python API and retry. The dashboard will not substitute mock data.</span></div> : activeView === 'history' ? <AuditHistoryView history={history} onReopen={reopen} mailboxPermissions={mailboxPermissions} /> : activeView === 'admin' ? <AdminView mailboxes={dashboard.mailboxes} connectedCount={dashboard.connectedMailboxes} /> : dashboard.permissions?.aggregateOnly ? <>
            <div className="page-intro"><div><span className="eyebrow">MANAGEMENT VIEW</span><h1>Mailbox overview</h1><p>Aggregate status only. Message details and actions are not available to this account.</p></div></div><KpiStrip stats={stats} />
          </> : !dashboard.permissions?.canViewMail ? <>
            <div className="page-intro"><div><span className="eyebrow">ACCESS SCOPE</span><h1>Mailbox access is not assigned</h1><p>Your account can configure monitor settings but has no message-view grants.</p></div></div>
          </> : <>
            <div className="page-intro"><div><span className="eyebrow">SERVICE OPERATIONS <span>·</span> {dashboard.sourceMode === 'unconfigured' ? 'CONNECTOR SETUP REQUIRED' : dashboard.sourceMode === 'degraded' ? 'CONNECTOR DEGRADED' : 'LIVE API'}</span><h1>{pageTitles[activeView]?.[0] ?? 'Operations dashboard'}</h1><p>{pageTitles[activeView]?.[1] ?? 'Mailbox acknowledgement status'}</p></div><div className="intro-time"><span className="health-state warning"><i /> {dashboard.sourceMode === 'unconfigured' ? 'Graph mailbox sync not configured' : `${dashboard.connectedMailboxes} of ${dashboard.totalMailboxes} sources healthy`}</span><b>{new Date(now).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })} · {dashboard.reportTimezone}</b></div></div>
            {(dashboard.sourceMode !== 'live' || dashboard.connectedMailboxes !== dashboard.totalMailboxes) && <div className="demo-banner"><ShieldCheck size={15} /><span><b>{dashboard.sourceMode === 'unconfigured' ? 'Mailbox synchronization is not configured.' : 'Mailbox synchronization needs attention.'}</b> {dashboard.sourceMode === 'unconfigured' ? 'No live messages will appear until Microsoft Graph access is configured for the approved source mailboxes.' : 'One or more sources are not reporting a healthy Graph sync.'}</span></div>}
            <KpiStrip stats={stats} />
            {activeView === 'pending' ? <AttentionTable rows={emails} now={now} onAcknowledge={acknowledge} acknowledgingIds={acknowledgingIds} mailboxPermissions={mailboxPermissions} hasMore={Boolean(nextCursor)} onLoadMore={loadMore} title="All pending emails" subtitle="Unacknowledged deliveries · overdue emails are prioritized" /> : <>
              <div className={`workspace-split ${activeView === 'mailboxes' ? 'mailbox-view-split' : ''}`}>
                <MailboxGrid mailboxes={dashboard.mailboxes} selectedId={selectedMailbox?.id} onSelect={setSelectedId} />
                <MailboxDetail mailbox={selectedMailbox} emails={detailEmails} now={now} onAcknowledge={acknowledge} onOpen={openOutlook} acknowledgingIds={acknowledgingIds} permissions={mailboxPermissions[selectedMailbox?.id] ?? {}} />
              </div>
              {activeView === 'dashboard' && <AttentionTable rows={emails} now={now} onAcknowledge={acknowledge} acknowledgingIds={acknowledgingIds} mailboxPermissions={mailboxPermissions} hasMore={Boolean(nextCursor)} onLoadMore={loadMore} />}
            </>}
          </>}
          <footer className="app-footer"><span>© 2026 SYSNET ONE <i /> Mail Monitoring Centre</span><span><ShieldCheck size={13} /> {dashboard?.sourceMode === 'unconfigured' ? 'Graph mailbox synchronization not configured' : 'Authenticated monitor data'}</span></footer>
        </div>
      </main>
    </div>
    <OutlookFallback email={previewEmail} onClose={() => setPreviewEmail(null)} />
    {toast && <div className="toast-message" role="status"><span><Check size={14} /></span>{toast}</div>}
  </div>
}

function EntraApp() {
  const { instance, accounts, inProgress } = useMsal()
  const isAuthenticated = useIsAuthenticated()
  const account = instance.getActiveAccount() ?? accounts[0]
  const [signInError, setSignInError] = useState('')

  useEffect(() => {
    if (account && instance.getActiveAccount() !== account) instance.setActiveAccount(account)
  }, [account, instance])

  useEffect(() => {
    const callbackId = instance.addEventCallback((message) => {
      if (message.eventType === EventType.LOGIN_FAILURE || message.eventType === EventType.ACQUIRE_TOKEN_FAILURE) {
        setSignInError(message.error?.message ?? 'Microsoft Entra sign-in failed.')
      }
    })
    return () => {
      if (callbackId) instance.removeEventCallback(callbackId)
    }
  }, [instance])

  const signIn = async () => {
    setSignInError('')
    try {
      await instance.loginRedirect({
        scopes: [...new Set([...loginRequest.scopes, ...apiTokenRequest.scopes])],
      })
    } catch (error) {
      setSignInError(error instanceof Error ? error.message : 'Unable to start Microsoft Entra sign-in.')
    }
  }

  const signOut = async () => {
    await instance.logoutRedirect({ account })
  }

  if (!isAuthenticated || !account) {
    return <SignInScreen
      onSignIn={signIn}
      busy={inProgress !== InteractionStatus.None}
      error={signInError}
    />
  }

  return <MonitorApp account={account} onSignOut={signOut} />
}

function LocalAuthApp() {
  const [account, setAccount] = useState(getLocalAccount)
  const [signInError, setSignInError] = useState('')
  const [busy, setBusy] = useState(false)

  const signIn = async (username, password) => {
    setSignInError('')
    setBusy(true)
    try {
      setAccount(await signInLocal(username, password))
    } catch (error) {
      setSignInError(error instanceof Error ? error.message : 'Local sign-in failed.')
    } finally {
      setBusy(false)
    }
  }

  const signOut = () => {
    signOutLocal()
    setAccount(null)
  }

  if (!account) {
    return <SignInScreen localMode onLocalSignIn={signIn} busy={busy} error={signInError} />
  }
  return <MonitorApp account={account} onSignOut={signOut} />
}

function App() {
  return localAuthEnabled ? <LocalAuthApp /> : <EntraApp />
}

export default App
