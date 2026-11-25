import { createTheme } from '@mui/material/styles'
import { darkTokens, lightTokens, type AppTokens } from './tokens'

declare module '@mui/material/styles' {
  interface Palette {
    app: AppTokens
  }
  interface PaletteOptions {
    app?: AppTokens
  }
}

const scheme = (t: AppTokens, mode: 'light' | 'dark') => ({
  palette: {
    mode,
    primary: { main: t.accent, contrastText: t.accentText },
    error: { main: t.err },
    warning: { main: t.warn },
    success: { main: t.ok },
    background: { default: t.bg, paper: t.surface },
    text: { primary: t.text, secondary: t.muted },
    divider: t.border,
    app: t,
  },
})

export const theme = createTheme({
  cssVariables: { colorSchemeSelector: 'data' },
  defaultColorScheme: 'light',
  colorSchemes: { light: scheme(lightTokens, 'light'), dark: scheme(darkTokens, 'dark') },
  typography: { fontFamily: 'Inter, system-ui, -apple-system, sans-serif' },
  shape: { borderRadius: 8 },
})

/** Design token names (e.g. --surface2) used by the component CSS. */
export const TOKEN_NAMES = Object.keys(lightTokens) as (keyof AppTokens)[]
