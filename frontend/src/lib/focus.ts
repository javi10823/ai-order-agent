import type { AgentResponse } from '../types/api'
import type { Busy } from './panel'

/**
 * Changes whenever the proposal panel shows something new (run, clarification round, decision, new proposal
 * version). null while there is nothing to show or the panel is busy processing.
 */
export function panelKey(response: AgentResponse | null, busy: Busy): string | null {
  if (!response || busy === 'run' || busy === 'clarify') return null
  return [response.execution_id, response.status, response.proposal?.version ?? 0, response.metrics.clarification_rounds].join('|')
}

interface Heading {
  tabIndex: number
  focus(o?: { preventScroll?: boolean }): void
}
interface Section {
  scrollIntoView(o?: { block?: string; behavior?: string }): void
  querySelector(sel: string): Heading | null
}
interface FocusRoot {
  querySelector(sel: string): Section | null
}

/** Scrolls the top of the proposal panel into view and moves focus to its heading, so the new state is visible and announced. */
export function focusPanelHeading(root: FocusRoot, reduceMotion = false): boolean {
  const section = root.querySelector('.area-b')
  const h = section?.querySelector('h2')
  if (!section || !h) return false
  h.tabIndex = -1
  h.focus({ preventScroll: true })
  section.scrollIntoView({ block: 'start', behavior: reduceMotion ? 'auto' : 'smooth' })
  return true
}
