// Exact tokens from design/project/*.dc.html (.t-light / .t-dark). Union of every screen's variables.
export interface AppTokens {
  bg: string
  surface: string
  surface2: string
  border: string
  text: string
  muted: string
  accent: string
  accentText: string
  accentSoft: string
  ok: string
  okSoft: string
  okBorder: string
  warn: string
  warnSoft: string
  warnBorder: string
  err: string
  errSoft: string
  errBorder: string
  ai: string
  aiSoft: string
  tool: string
  toolSoft: string
  det: string
  detSoft: string
  human: string
  humanSoft: string
  neutralSoft: string
  skel: string
  shadow: string
}

export const lightTokens: AppTokens = {
  bg: '#F4F5F7',
  surface: '#FFFFFF',
  surface2: '#F8F9FB',
  border: '#E2E5EA',
  text: '#111827',
  muted: '#59616F',
  accent: '#2F5BEA',
  accentText: '#FFFFFF',
  accentSoft: '#EAF0FF',
  ok: '#17734A',
  okSoft: '#E6F4EC',
  okBorder: '#A9D8BE',
  warn: '#8A5300',
  warnSoft: '#FFF5E0',
  warnBorder: '#F0D193',
  err: '#B42318',
  errSoft: '#FDECEA',
  errBorder: '#F3B8B1',
  ai: '#5B3FD6',
  aiSoft: '#EFEBFF',
  tool: '#0B6874',
  toolSoft: '#E2F3F5',
  det: '#3A4250',
  detSoft: '#ECEEF2',
  human: '#8A5300',
  humanSoft: '#FFF5E0',
  neutralSoft: '#ECEEF2',
  skel: '#ECEEF2',
  shadow: '0 1px 2px rgba(16,24,40,.05),0 1px 3px rgba(16,24,40,.07)',
}

export const darkTokens: AppTokens = {
  bg: '#0C0F14',
  surface: '#141920',
  surface2: '#191F28',
  border: '#27303B',
  text: '#E7EAF0',
  muted: '#9AA4B3',
  accent: '#7D9BFF',
  accentText: '#0C0F14',
  accentSoft: '#1C2541',
  ok: '#52C48D',
  okSoft: '#11281E',
  okBorder: '#1F5A3C',
  warn: '#F2B64C',
  warnSoft: '#272010',
  warnBorder: '#57421A',
  err: '#F7857C',
  errSoft: '#2B1614',
  errBorder: '#5C2A25',
  ai: '#B0A0FF',
  aiSoft: '#221C3B',
  tool: '#62D0DB',
  toolSoft: '#0F282C',
  det: '#C5CCD6',
  detSoft: '#1F2631',
  human: '#F2B64C',
  humanSoft: '#272010',
  neutralSoft: '#1F2631',
  skel: '#222A35',
  shadow: '0 1px 2px rgba(0,0,0,.45)',
}
