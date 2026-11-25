import type { PolicyStatus } from '../types/api'

/** Status pill for a policy card (Main.dc.html): On time = ok, Late = err, Applies = warn, Info = muted. */
export function policyStatusView(status: PolicyStatus | undefined): { label: string; pill: string } {
  switch (status) {
    case 'on_time':
      return { label: 'On time', pill: 'pill pill-ok' }
    case 'late':
      return { label: 'Late', pill: 'pill pill-err' }
    case 'applies':
      return { label: 'Applies', pill: 'pill pill-warn' }
    default:
      return { label: 'Info', pill: 'pill pill-neutral' }
  }
}
