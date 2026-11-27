import type { PolicyStatus } from '../types/api'
import { t } from '../i18n'

/** Status pill for a policy card (Main.dc.html): On time = ok, Late = err, Applies = warn, Info = muted. */
export function policyStatusView(status: PolicyStatus | undefined): { label: string; pill: string } {
  switch (status) {
    case 'on_time':
      return { label: t('pol.on_time'), pill: 'pill pill-ok' }
    case 'late':
      return { label: t('pol.late'), pill: 'pill pill-err' }
    case 'applies':
      return { label: t('pol.applies'), pill: 'pill pill-warn' }
    default:
      return { label: t('pol.info'), pill: 'pill pill-neutral' }
  }
}
