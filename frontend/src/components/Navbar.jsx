import { useState } from 'react'
import { Bell, ChevronDown, LogOut, RefreshCw, ShieldCheck } from 'lucide-react'

export default function Navbar({ lastUpdated, overdueCount, connectedCount, totalMailboxes, sourceMode, onRefresh, refreshing, userName, userEmail, onSignOut }) {
  const [profileOpen, setProfileOpen] = useState(false)
  const [notificationsOpen, setNotificationsOpen] = useState(false)
  const unavailable = sourceMode === 'unavailable' || sourceMode === 'unconfigured'
  const initials = (userName || userEmail || 'User').split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase()

  return (
    <header className="topbar">
      <a className="brand" href="#" aria-label="SYSNET ONE Mail Monitoring Centre">
        <span className="brand-mark"><ShieldCheck size={21} strokeWidth={2.2} /></span>
        <span className="brand-name">SYSNET <b>ONE</b></span>
        <span className="brand-divider" />
        <span className="brand-product">Mail Monitoring Centre</span>
      </a>
      <div className="topbar-actions">
        <span className={`live-pill ${unavailable ? 'demo' : ''}`}><span className="live-dot" /> {sourceMode === 'unavailable' ? 'API unavailable' : sourceMode === 'unconfigured' ? 'Graph mailbox sync not configured' : 'Live Monitoring'} {totalMailboxes > 0 && <span className="live-hours">({connectedCount}/{totalMailboxes} sources)</span>}</span>
        <button className="updated-button" onClick={onRefresh} title="Refresh dashboard" disabled={refreshing}>
          <span>Last updated <b>{lastUpdated || '—'}</b></span><RefreshCw size={14} className={refreshing ? 'refreshing-icon' : ''} />
        </button>
        <div className="notification-wrap">
          <button className="icon-button notification-button" aria-label={`${overdueCount} overdue email notifications`} aria-expanded={notificationsOpen} onClick={() => setNotificationsOpen(!notificationsOpen)}>
            <Bell size={18} />
            {overdueCount > 0 && <span className="notification-count">{overdueCount}</span>}
          </button>
          {notificationsOpen && <div className="popover notification-popover">
            <div className="popover-title">Overdue email alerts</div>
            <p>{overdueCount ? `${overdueCount} pending delivery${overdueCount === 1 ? '' : 'ies'} have passed their saved acknowledgement due time.` : 'No overdue deliveries in the current snapshot.'}</p>
          </div>}
        </div>
        <div className="profile-wrap">
          <button className="profile-button" aria-expanded={profileOpen} onClick={() => setProfileOpen(!profileOpen)}>
            <span className="avatar">{initials}</span><span className="profile-name">{userName || userEmail}</span><ChevronDown size={14} />
          </button>
          {profileOpen && <div className="popover profile-popover">
            <div className="profile-popover-name">{userName}</div>
            <div className="profile-popover-role">{userEmail}</div>
            <button onClick={() => { setProfileOpen(false); onSignOut() }}><LogOut size={15} /> Sign out</button>
          </div>}
        </div>
      </div>
    </header>
  )
}
