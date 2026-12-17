import { ArrowRight, ShieldCheck } from 'lucide-react'

export default function SignInScreen({ onSignIn, busy = false, error = '', setupRequired = false }) {
  return <main className="signin-screen">
    <section className="signin-card">
      <span className="signin-brand-mark"><ShieldCheck size={26} /></span>
      <span className="eyebrow">SYSNET ONE</span>
      <h1>Mail Monitoring Centre</h1>
      {setupRequired ? <>
        <p>Microsoft Entra sign-in has not been configured for this frontend.</p>
        <div className="signin-error" role="alert">Set the VITE_ENTRA_TENANT_ID, VITE_ENTRA_CLIENT_ID and VITE_ENTRA_API_SCOPE values in frontend/.env, then restart Vite.</div>
      </> : <>
        <p>Sign in with your organization account to access mailbox monitoring and audit records.</p>
        {error && <div className="signin-error" role="alert">{error}</div>}
        <button className="signin-button" type="button" onClick={onSignIn} disabled={busy}>
          {busy ? 'Connecting to Microsoft Entra…' : 'Sign in with Microsoft'} <ArrowRight size={17} />
        </button>
        <small>Access is governed by your assigned mailbox and action permissions.</small>
      </>}
    </section>
  </main>
}
