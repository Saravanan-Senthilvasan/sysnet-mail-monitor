import { AlertTriangle, Check, CircleAlert, Mail, Search, Unplug } from 'lucide-react'
import { useMemo, useState } from 'react'

const categories = ['All', 'Helpdesk', 'Sales', 'Monitoring', 'Shared']

export default function MailboxGrid({ mailboxes, selectedId, onSelect }) {
  const [category, setCategory] = useState('All')
  const [attentionOnly, setAttentionOnly] = useState(false)
  const [search, setSearch] = useState('')

  const filtered = useMemo(() => mailboxes.filter((mailbox) =>
    (category === 'All' || mailbox.category === category) &&
    (!attentionOnly || mailbox.pendingCount > 0 || mailbox.healthStatus !== 'healthy') &&
    `${mailbox.name} ${mailbox.email}`.toLowerCase().includes(search.toLowerCase()),
  ), [mailboxes, category, attentionOnly, search])

  return <section className="panel mailbox-panel">
    <div className="panel-heading mailbox-heading">
      <div><h2>Mailbox status overview</h2><p>Server snapshot · includes provider health and current SLA risk</p></div>
      <label className="mailbox-search"><Search size={14} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Find mailbox" aria-label="Find mailbox" /></label>
    </div>
    <div className="mailbox-filters">
      <div className="category-pills">
        {categories.map((name) => {
          const count = name === 'All' ? mailboxes.length : mailboxes.filter((mailbox) => mailbox.category === name).length
          return <button key={name} className={`category-pill ${category === name ? 'selected' : ''}`} aria-pressed={category === name} onClick={() => setCategory(name)}>{name}<span>{count}</span></button>
        })}
      </div>
      <label className="attention-toggle"><input type="checkbox" checked={attentionOnly} onChange={(event) => setAttentionOnly(event.target.checked)} /><span>Attention only</span></label>
    </div>
    <div className="mailbox-grid">
      {filtered.map((mailbox) => {
        const status = mailbox.overdueCount ? 'overdue' : mailbox.pendingCount ? 'pending' : mailbox.healthStatus !== 'healthy' ? 'offline' : 'clear'
        const statusText = status === 'clear' ? 'All clear' : status === 'overdue' ? 'SLA breached' : status === 'pending' ? 'Awaiting acknowledgement' : mailbox.healthStatus === 'error' ? 'Sync error' : 'Not connected'
        const StatusIcon = status === 'clear' ? Check : status === 'overdue' ? CircleAlert : status === 'pending' ? Mail : Unplug
        return <button key={mailbox.id} className={`mailbox-card state-${status} ${selectedId === mailbox.id ? 'chosen' : ''}`} aria-pressed={selectedId === mailbox.id} onClick={() => onSelect(mailbox.id)}>
          <div className="mailbox-card-top">
            <span className={`mailbox-status-icon ${status}`}><StatusIcon size={14} /></span>
            <span className={`status-label ${status}`}>{statusText}</span>
          </div>
          <span className="mailbox-name">{mailbox.name}</span>
          <span className="mailbox-email">{mailbox.email}</span>
          <div className="mailbox-card-foot"><span>{mailbox.category}</span><span className={`mail-count ${status}`}>{mailbox.pendingCount} pending{mailbox.overdueCount ? ` · ${mailbox.overdueCount} overdue` : ''}</span></div>
          <div className="mailbox-health-line">{mailbox.healthStatus === 'healthy' ? `Last sync ${mailbox.lastSuccessfulSyncAt ? new Date(mailbox.lastSuccessfulSyncAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'not reported'}` : <><AlertTriangle size={10} /> {mailbox.healthStatus === 'error' ? 'Provider sync failed' : 'Provider connection not configured'}</>}</div>
        </button>
      })}
      {filtered.length === 0 && <div className="empty-state">No mailboxes match these filters.</div>}
    </div>
    <div className="mailbox-grid-footer"><span>Showing {filtered.length} of {mailboxes.length} mailboxes</span><span><i className="legend-dot green" /> Healthy <i className="legend-dot amber" /> Pending <i className="legend-dot red" /> Overdue <i className="legend-dot gray" /> Unavailable</span></div>
  </section>
}
