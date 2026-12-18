import { Activity, AlertTriangle, CheckCircle2, Clock3, ShieldCheck, Unplug } from 'lucide-react'

export default function TvDisplayView({ mailboxes, summary, aggregateOnly = false, now, sourceMode, onExit }) {
  const pendingCount = aggregateOnly ? summary.pending : mailboxes.reduce((sum, mailbox) => sum + mailbox.pendingCount, 0)
  const overdueCount = aggregateOnly ? summary.overdue : mailboxes.reduce((sum, mailbox) => sum + mailbox.overdueCount, 0)
  const totalMailboxCount = aggregateOnly ? summary.totalMailboxes : mailboxes.length
  const connectedCount = aggregateOnly ? summary.connected : mailboxes.filter((mailbox) => mailbox.healthStatus === 'healthy').length
  const states = mailboxes.map((mailbox) => {
    const status = mailbox.overdueCount ? 'overdue' : mailbox.pendingCount ? 'pending' : mailbox.healthStatus === 'healthy' ? 'clear' : 'offline'
    return { ...mailbox, status }
  })

  return <main className="tv-view">
    <header className="tv-header"><div className="tv-brand"><span className="brand-mark"><ShieldCheck size={23} /></span><div><b>SYSNET ONE</b><span>MAIL MONITORING CENTRE</span></div></div><div className={`tv-live ${sourceMode !== 'live' || connectedCount !== totalMailboxCount ? 'tv-demo' : ''}`}><i /> {sourceMode === 'unconfigured' ? 'MAILBOX SYNC NOT CONFIGURED' : sourceMode !== 'live' || connectedCount !== totalMailboxCount ? 'MAILBOX SYNC DEGRADED' : 'MONITOR STATUS'} <span>{connectedCount}/{totalMailboxCount} sources</span></div><div className="tv-clock">{new Date(now).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}<span>{new Date(now).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}</span></div><button className="tv-exit" onClick={onExit}>Exit wallboard</button></header>
    {(sourceMode !== 'live' || connectedCount !== totalMailboxCount) && <div className="tv-health-warning"><Unplug size={15} /><span><b>{sourceMode === 'unconfigured' ? 'Mailbox synchronization is not configured:' : 'Mailbox synchronization needs attention:'}</b> {sourceMode === 'unconfigured' ? 'No real messages are available until Graph access is configured for approved source mailboxes.' : 'One or more configured sources are not reporting a healthy sync.'}</span></div>}
    <section className="tv-summary">
      <div className="tv-title"><div><span className="eyebrow">OPERATIONS OVERVIEW</span><h1>Mailbox health at a glance</h1><p>{aggregateOnly ? 'Aggregate-only view' : `Server-derived status across ${totalMailboxCount} permitted source mailboxes`}</p></div><span className="tv-updated"><Activity size={14} /> SERVER SNAPSHOT</span></div>
      <div className="tv-kpis">
        <div><span><Activity size={17} /> MONITORED MAILBOXES</span><b>{totalMailboxCount}<small> / {connectedCount} connected</small></b></div>
        <div><span><Clock3 size={17} /> AWAITING ACKNOWLEDGEMENT</span><b>{pendingCount}<small> open deliveries</small></b></div>
        <div className="tv-overdue-kpi"><span><AlertTriangle size={17} /> SLA BREACHED</span><b>{overdueCount}<small> require escalation</small></b></div>
        <div className="tv-healthy-kpi"><span><CheckCircle2 size={17} /> CONNECTED / HEALTHY</span><b>{connectedCount}<small> healthy connections</small></b></div>
      </div>
    </section>
    {!aggregateOnly && <section className="tv-mailboxes"><div className="tv-section-heading"><div><h2>Shared mailbox status</h2><p>Due time is snapshotted for each delivery; health is independent of email counts</p></div><div className="tv-legend"><span><i className="legend-dot green" />All clear</span><span><i className="legend-dot amber" />Pending</span><span><i className="legend-dot red" />SLA breached</span><span><i className="legend-dot gray" />Unavailable</span></div></div>
      <div className="tv-mailbox-grid">{states.map((mailbox) => (
        <article className={`tv-mailbox-card state-${mailbox.status}`} key={mailbox.id}>
          <div className="tv-card-top"><b>{mailbox.name}</b><span className={`status-label ${mailbox.status}`}>{mailbox.status === 'clear' ? 'ALL CLEAR' : mailbox.status === 'overdue' ? 'SLA BREACHED' : mailbox.status === 'pending' ? 'PENDING' : 'UNAVAILABLE'}</span></div>
          <span className="tv-category">{mailbox.category} <span>·</span> {mailbox.healthStatus === 'healthy' ? 'Connected' : mailbox.healthStatus === 'error' ? 'Sync error' : 'Connection not configured'}</span>
          <div className="tv-card-bottom"><span>{mailbox.pendingCount ? `${mailbox.pendingCount} ${mailbox.pendingCount === 1 ? 'delivery' : 'deliveries'} awaiting acknowledgement` : mailbox.healthStatus === 'healthy' ? 'No pending emails' : 'Health cannot be verified'}</span>{mailbox.overdueCount > 0 && <b><AlertTriangle size={13} /> {mailbox.overdueCount} overdue</b>}</div>
        </article>
      ))}</div>
    </section>}
    <footer className="tv-footer"><span><ShieldCheck size={14} /> SYSNET ONE · Read-only wallboard</span><span>{aggregateOnly ? 'AGGREGATE-ONLY ACCOUNT' : `ACKNOWLEDGEMENT TARGET ${mailboxes.length ? `${Math.round(mailboxes[0].ackSlaSeconds / 60)} MINUTES` : 'NOT CONFIGURED'}`}</span></footer>
  </main>
}
