import type { ApiFailure } from '../api/client'
import { t } from '../i18n'
import { errorMessage } from '../i18n/backend'

/** Typed API error with the correlation id for support. */
export function ErrorNotice({ error, onDismiss, style }: { error: ApiFailure; onDismiss?: () => void; style?: React.CSSProperties }) {
  return (
    <div role="alert" className="banner banner-err" style={{ flexDirection: 'column', gap: 6, ...style }}>
      <div style={{ fontWeight: 600, color: 'var(--err)' }}>{errorMessage(error.code, error.message)}</div>
      <div className="small" style={{ color: 'var(--text)' }}>
        <span className="mono">{error.code}</span>
        {error.status ? <> · HTTP {error.status}</> : null}
        {error.correlationId && (
          <>
            {' · '}{t('err.correlation')} <span className="mono">{error.correlationId}</span>
          </>
        )}
      </div>
      {onDismiss && (
        <div>
          <button type="button" className="btn" style={{ height: 44, padding: '0 14px', fontWeight: 500 }} onClick={onDismiss}>{t('common.dismiss')}</button>
        </div>
      )}
    </div>
  )
}
