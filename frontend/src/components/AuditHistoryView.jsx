import { CheckCircle2, MailPlus, RotateCcw, Search } from 'lucide-react'
import { useMemo, useState } from 'react'

function eventLabel(eventType) {
  if (eventType === 'mail.email.received') return 'Received'
  if (eventType === 'mail.email.reopened') return 'Reopened'
  if (eventType === 'mail.email.acknowledged') return 'Acknowledged'
  return eventType
}

export default function AuditHistoryView({ history, onReopen, mailboxPermissions = {} }) {
  const [query, setQuery] = useState('')
  const filtered = useMemo(() => history.filter((entry) => {
    const haystack = `${entry.subject} ${entry.actor} ${entry.mailboxName} ${entry.reason ?? ''} ${eventLabel(entry.eventType)}`.toLowerCase()
    return haystack.includes(query.toLowerCase())
  }), [history, query])
  const latestEventByDelivery = useMemo(() => {
    const latest = new Map()
    history.forEach((entry) => {
      if (!latest.has(entry.deliveryId)) latest.set(entry.deliveryId, entry.id)
    })
    return latest
  }, [history])

  return <section className="panel history-panel">
    <div className="panel-heading attention-heading"><div><h2>History &amp; audit</h2><p>Acknowledgements, supervisor reopen events, actors, timestamps, and reasons</p></div></div>
    <div className="history-toolbar"><label className="history-search"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search subject, mailbox, actor or reason" /></label><span>{filtered.length} audit {filtered.length === 1 ? 'event' : 'events'}</span></div>
    <div className="table-scroll"><table className="attention-table history-table"><thead><tr><th>Mailbox</th><th>Subject</th><th>Actor</th><th>Event</th><th>Occurred at</th><th>Reason / SLA</th><th><span className="sr-only">Action</span></th></tr></thead><tbody>
      {filtered.map((entry) => {
        const canOfferReopen = entry.eventType === 'mail.email.acknowledged' && latestEventByDelivery.get(entry.deliveryId) === entry.id
        const canReopen = Boolean(mailboxPermissions[entry.mailboxId]?.canReopen)
        return <tr key={entry.id}>
          <td><span className="table-mailbox">{entry.mailboxName}</span></td>
          <td><span className="table-subject">{entry.subject}</span></td>
          <td><span className="audit-engineer"><span className="audit-avatar">{entry.actor.split(' ').map((word) => word[0]).join('').slice(0, 2)}</span>{entry.actor}</span></td>
          <td><span className={entry.eventType === 'mail.email.reopened' ? 'audit-reopened' : entry.eventType === 'mail.email.received' ? 'audit-received' : 'audit-success'}>{entry.eventType === 'mail.email.reopened' ? <RotateCcw size={14} /> : entry.eventType === 'mail.email.received' ? <MailPlus size={14} /> : <CheckCircle2 size={14} />}{eventLabel(entry.eventType)}</span></td>
          <td>{new Date(entry.occurredAt).toLocaleString([], { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })}</td>
          <td><span className={entry.breached ? 'audit-breach' : ''}>{entry.reason || (entry.breached ? 'Acknowledged after SLA due time' : '—')}</span></td>
          <td>{canOfferReopen && <button className="table-reopen" disabled={!canReopen} title="A supervisor grant for this mailbox is required to reopen" onClick={() => onReopen(entry)}><RotateCcw size={12} /> Reopen</button>}</td>
        </tr>
      })}
    </tbody></table>
    {filtered.length === 0 && <div className="table-empty"><span className="empty-check"><CheckCircle2 size={17} /></span><b>{history.length ? 'No matching records' : 'No audit records yet'}</b><span>{history.length ? 'Try another search.' : 'Acknowledgement and reopen events will be recorded here.'}</span></div>}</div>
    <div className="table-footer"><span>Audit events are persisted by the API</span><span>Entra ID is required for operator identity <i className="footer-sla-dot" /></span></div>
  </section>
}
