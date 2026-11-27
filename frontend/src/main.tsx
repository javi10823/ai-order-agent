import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { CssBaseline, ThemeProvider } from '@mui/material'
import InitColorSchemeScript from '@mui/material/InitColorSchemeScript'
import App from './App'
import { getLang, setLang } from './i18n'
import './styles.css'
import { GlobalTokens } from './theme/GlobalTokens'
import { theme } from './theme/theme'

setLang(getLang()) // sync <html lang> and the stored choice (Spanish by default)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <InitColorSchemeScript attribute="data" defaultMode="system" />
    <ThemeProvider theme={theme} defaultMode="system">
      <CssBaseline enableColorScheme />
      <GlobalTokens />
      <App />
    </ThemeProvider>
  </StrictMode>,
)
