import { InteractionRequiredAuthError } from '@azure/msal-browser'
import { getLocalAccessToken, localAuthEnabled } from './local.js'

const tenantId = import.meta.env.VITE_ENTRA_TENANT_ID?.trim() ?? ''
const clientId = import.meta.env.VITE_ENTRA_CLIENT_ID?.trim() ?? ''
const apiScope = import.meta.env.VITE_ENTRA_API_SCOPE?.trim() ?? ''

export const entraReady = Boolean(tenantId && clientId && apiScope)

export const msalConfig = {
  auth: {
    clientId,
    authority: `https://login.microsoftonline.com/${tenantId}`,
    redirectUri: import.meta.env.VITE_ENTRA_REDIRECT_URI || window.location.origin,
  },
  cache: {
    cacheLocation: 'sessionStorage',
    storeAuthStateInCookie: false,
  },
}

export const loginRequest = {
  scopes: ['openid', 'profile', 'email', apiScope].filter(Boolean),
}

export const apiTokenRequest = { scopes: [apiScope].filter(Boolean) }

let msalInstance

export function setMsalInstance(instance) {
  msalInstance = instance
}

export async function getApiAccessToken() {
  if (localAuthEnabled) return getLocalAccessToken()
  if (!msalInstance) throw new Error('Microsoft Entra sign-in is not initialized.')
  const account = msalInstance.getActiveAccount() ?? msalInstance.getAllAccounts()[0]
  if (!account) throw new Error('Sign in with Microsoft Entra to continue.')

  try {
    const result = await msalInstance.acquireTokenSilent({ ...apiTokenRequest, account })
    return result.accessToken
  } catch (error) {
    if (!(error instanceof InteractionRequiredAuthError)) throw error
    await msalInstance.acquireTokenRedirect({ ...apiTokenRequest, account })
    throw error
  }
}
