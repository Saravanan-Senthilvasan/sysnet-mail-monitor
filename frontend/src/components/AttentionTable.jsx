import { Check, Clock3, Search } from 'lucide-react'
import { useState } from 'react'

const dateTime = (timestamp) => new Date(timestamp).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })

export default function AttentionTable({ rows, now, onAcknowledge, acknowledgingIds = [], mailboxPermissions = {}, title = 'Emails requiring attention (all mailboxes)', subtitle = 'Unacknowledged emails sorted by overdue status and received time', hasMore = false, onLoadMore }) {
  const [query, setQuery] = useState('')
  const ordered = [...rows].filter((email) =>
    email.status === 'pending' &&
    `${email.mailboxName} ${email.subject} ${email.senderName} ${email.senderAddress}`.toLowerCase().includes(query.toLowerCase()),
  ).sort((a, b) =>
    Number(now < Date.parse(a.dueAt)) - Number(now < Date.parse(b.dueAt)) || Date.parse(a.receivedAt) - Date.parse(b.receivedAt),
  )

  return <section className="panel attention-panel">
    <div className="panel-heading attention-heading"><div><h2>{title}</h2><p>{subtitle}</p></div><div className="attention-tools"><label className="history-search queue-search"><Search size={14} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search loaded emails" aria-label="Search loaded emails" /></label></div></div>
    <div className="table-scroll"><table className="attention-table">
      <thead><tr><th>Mailbox</th><th>Subject</th><th>From</th><th>Received</th><th>Age</th><th>Status</th><th><span className="sr-only">Action</span></th></tr></thead>
      <tbody>{ordered.map((email) => {
        const age = Math.floor((now - Date.parse(email.receivedAt)) / 60_000)
        const isOverdue = now >= Date.parse(email.dueAt)
        const canAcknowledge = Boolean(mailboxPermissions[email.mailboxId]?.canAcknowledge)
        return <tr key={email.id}>
          <td><span className="table-mailbox">{email.mailboxName}</span></td>
          <td><span className="table-subject">{email.subject}</span></td><td>{email.senderName}</td><td>{dateTime(email.receivedAt)}</td>
          <td><span className={`table-age ${isOverdue ? 'overdue' : ''}`}><Clock3 size={12} />{age} min</span></td>
          <td><span className={`email-status ${isOverdue ? 'overdue' : 'pending'}`}>{isOverdue ? 'Overdue' : 'Pending'}</span></td>
          <td><button className="table-ack" title={canAcknowledge ? undefined : 'You do not have acknowledgement permission for this mailbox'} disabled={!canAcknowledge || acknowledgingIds.includes(email.id)} onClick={() => onAcknowledge(email)}><Check size={12} /> {acknowledgingIds.includes(email.id) ? '…' : 'Ack'}</button></td>
        </tr>
      })}</tbody>
    </table>{ordered.length === 0 && <div className="table-empty"><span className="empty-check"><Check size={17} /></span><b>All clear</b><span>No emails are waiting for acknowledgement.</span></div>}</div>
    {hasMore && <div className="load-more-row"><button className="export-button" onClick={onLoadMore}>Load more pending emails</button></div>}
    <div className="table-footer"><span>Showing <b>{ordered.length}</b> {ordered.length === 1 ? 'email' : 'emails'}{hasMore ? ' · more available' : ''}</span><span>Age is measured from original receipt <i className="footer-sla-dot" /></span></div>
  </section>
}
