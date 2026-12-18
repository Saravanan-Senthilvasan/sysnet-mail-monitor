import { ArrowUpRight, Check, Clock3, ExternalLink, Inbox, Mail, ShieldCheck, Unplug } from 'lucide-react'

const formatTime = (timestamp) => new Date(timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

export default function MailboxDetail({ mailbox, emails, now, onAcknowledge, onOpen, acknowledgingIds = [], permissions = {} }) {
  if (!mailbox) return <section className="panel detail-panel detail-empty"><Inbox size={24} /><b>Select a mailbox</b><span>Choose an inbox to view its current status.</span></section>
  const pending = emails.filter((email) => email.mailboxId === mailbox.id && email.status === 'pending').sort((a, b) => Date.parse(a.receivedAt) - Date.parse(b.receivedAt))
  const overdue = pending.filter((email) => now >= Date.parse(email.dueAt)).length
  const oldest = pending.length ? Math.floor((now - Math.min(...pending.map((email) => Date.parse(email.receivedAt)))) / 60_000) : null
  const connected = mailbox.healthStatus === 'healthy'

  return <section className="panel detail-panel">
    <div className="detail-header">
      <div className="detail-mailbox-icon"><Mail size={18} /></div>
      <div className="detail-title"><h2>{mailbox.name}</h2><span>{mailbox.email}</span></div>
      <div className="detail-badges"><span className="pending-count-badge">{pending.length} pending ({overdue} overdue)</span></div>
    </div>
    {!connected && <div className="detail-health-warning"><Unplug size={13} /> {mailbox.healthStatus === 'error' ? `Microsoft Graph synchronization failed: ${mailbox.syncError ?? 'check worker logs for details.'}` : 'Microsoft Graph synchronization is not configured for this mailbox.'}</div>}
    <div className="detail-list-title"><div><h3>Pending emails</h3><span>{pending.length ? 'Oldest first · SLA uses saved due time' : 'You’re all caught up'}</span></div>{pending.length > 0 && <span className="detail-list-total">{pending.length} shown</span>}</div>
    {pending.length > 0 ? <div className="pending-list">
      {pending.map((email) => {
        const age = Math.floor((now - Date.parse(email.receivedAt)) / 60_000)
        const isOverdue = now >= Date.parse(email.dueAt)
        return <article className="pending-email" key={email.id}>
          <div className="pending-email-main"><div className="pending-subject">{email.subject}</div><div className="pending-from">{email.senderName} <span>·</span> {email.senderAddress}</div></div>
          <div className="pending-meta"><span className="received-time">{formatTime(email.receivedAt)}</span><span className="age-text"><Clock3 size={12} />{age} min</span><span className={`email-status ${isOverdue ? 'overdue' : 'pending'}`}>{isOverdue ? 'Overdue' : 'Pending'}</span></div>
          <div className="pending-actions"><button className="preview-action" title="Open in Outlook or show search details" aria-label={`Open in Outlook: ${email.subject}`} onClick={() => onOpen(email)}><ExternalLink size={14} /></button><button className="ack-button" title={permissions.canAcknowledge ? undefined : 'You do not have acknowledgement permission for this mailbox'} disabled={!permissions.canAcknowledge || acknowledgingIds.includes(email.id)} onClick={() => onAcknowledge(email)}><Check size={13} /> {acknowledgingIds.includes(email.id) ? 'Acknowledging…' : 'Acknowledge'}</button></div>
        </article>
      })}
    </div> : <div className="detail-clear"><span><ShieldCheck size={19} /></span><b>No pending emails</b><small>New messages will appear here after provider ingestion.</small></div>}
    <div className="summary-box">
      <div className="summary-title"><span>Mailbox summary</span><span className={`connected-mark ${connected ? '' : 'not-connected'}`}>{connected ? <><i /> Connected</> : <><Unplug size={11} /> {mailbox.healthStatus === 'error' ? 'Sync error' : 'Not connected'}</>}</span></div>
      <div className="summary-metrics">
        <div><span>Received today</span><b>{mailbox.receivedToday}</b></div>
        <div><span>Pending</span><b className="metric-amber">{mailbox.pendingCount}</b></div>
        <div><span>Overdue</span><b className={mailbox.overdueCount ? 'metric-red' : ''}>{mailbox.overdueCount}</b></div>
        <div><span>Oldest pending</span><b>{oldest === null ? '—' : `${oldest} min`}</b></div>
      </div>
      <div className="sla-note"><ShieldCheck size={13} /><span>Acknowledgement target</span><b>{Math.round(mailbox.ackSlaSeconds / 60)} minutes</b><ArrowUpRight size={13} /></div>
    </div>
  </section>
}
