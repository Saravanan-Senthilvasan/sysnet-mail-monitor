const LOCAL_TOKEN_KEY = 'sysnet-mail-monitor.local-token'
const LOCAL_ACCOUNT_KEY = 'sysnet-mail-monitor.local-account'

export const localAuthEnabled = import.meta.env.VITE_AUTH_MODE?.trim().toLowerCase() === 'local'

export function getLocalAccessToken() {
  const token = sessionStorage.getItem(LOCAL_TOKEN_KEY)
  if (!token) throw new Error('Sign in with the local development account to continue.')
  return token
}

export function getLocalAccount() {
  const account = sessionStorage.getItem(LOCAL_ACCOUNT_KEY)
  if (!account) return null
  try {
    return JSON.parse(account)
  } catch {
    signOutLocal()
    return null
  }
}

export async function signInLocal(username, password) {
  const response = await fetch('/api/v1/auth/local/login', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  const payload = await response.json()
  if (!response.ok) {
    throw new Error(payload.detail ?? `Sign-in failed (${response.status}).`)
  }
  sessionStorage.setItem(LOCAL_TOKEN_KEY, payload.accessToken)
  sessionStorage.setItem(LOCAL_ACCOUNT_KEY, JSON.stringify(payload.user))
  return payload.user
}

export function signOutLocal() {
  sessionStorage.removeItem(LOCAL_TOKEN_KEY)
  sessionStorage.removeItem(LOCAL_ACCOUNT_KEY)
}
