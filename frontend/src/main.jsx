import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { MsalProvider } from '@azure/msal-react'
import { PublicClientApplication } from '@azure/msal-browser'
import './index.css'
import App from './App.jsx'
import SignInScreen from './components/SignInScreen.jsx'
import { entraReady, msalConfig, setMsalInstance } from './auth/entra.js'
import { localAuthEnabled } from './auth/local.js'

const root = createRoot(document.getElementById('root'))

if (localAuthEnabled) {
  root.render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
} else if (!entraReady) {
  root.render(<SignInScreen setupRequired />)
} else {
  const msalInstance = new PublicClientApplication(msalConfig)
  setMsalInstance(msalInstance)
  root.render(
    <StrictMode>
      <MsalProvider instance={msalInstance}>
        <App />
      </MsalProvider>
    </StrictMode>,
  )
}
