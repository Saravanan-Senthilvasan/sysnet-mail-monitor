import { ArrowRight, ShieldCheck } from 'lucide-react'
import { useState } from 'react'

export default function SignInScreen({ onSignIn, onLocalSignIn, busy = false, error = '', setupRequired = false, localMode = false }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')

  return <main className="signin-screen">
    <section className="signin-card">
      <span className="signin-brand-mark"><ShieldCheck size={26} /></span>
      <span className="eyebrow">SYSNET ONE</span>
      <h1>Mail Monitoring Centre</h1>
      {localMode ? <>
        <p>Sign in with the temporary local development account.</p>
        {error && <div className="signin-error" role="alert">{error}</div>}
        <form className="signin-form" onSubmit={(event) => {
          event.preventDefault()
          onLocalSignIn(username, password)
        }}>
          <label>Username<input autoComplete="username" required value={username} onChange={(event) => setUsername(event.target.value)} /></label>
          <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
          <button className="signin-button" type="submit" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in locally'} <ArrowRight size={17} />
          </button>
        </form>
        <small>Development only. Mailbox access permissions are still enforced.</small>
      </> : setupRequired ? <>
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
