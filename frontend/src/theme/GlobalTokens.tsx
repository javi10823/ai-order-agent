import GlobalStyles from '@mui/material/GlobalStyles'
import { TOKEN_NAMES } from './theme'

/** Exposes the theme's `palette.app` tokens as plain CSS variables (--surface, --accent, ...) so the design's CSS maps 1:1. */
export function GlobalTokens() {
  return (
    <GlobalStyles
      styles={(theme) => ({
        ':root': Object.fromEntries(TOKEN_NAMES.map((k) => [`--${k}`, theme.vars!.palette.app[k]])),
      })}
    />
  )
}
