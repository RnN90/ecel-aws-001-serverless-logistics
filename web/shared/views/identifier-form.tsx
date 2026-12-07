import { type FormEvent, useId, useState } from 'react'
import { ApiError } from '../api'
import { isIdentifier } from '../contract'
import { Alert, Button, Card, Input } from '../ui'
import { ErrorAlert, toApiError } from '../ui/error'

/** Formulário de um identificador, usado na busca e na criação. `onSubmit` devolve um aviso ou nada. */
export function IdentifierForm(props: {
  title: string
  action: string
  onSubmit: (id: string) => Promise<string | void>
  onSignIn: () => void
}) {
  const field = useId()
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setNotice(null)
    setError(null)
    if (!isIdentifier(value)) return setError(new ApiError('invalid', 'invalid_shipment_id'))
    setBusy(true)
    try {
      setNotice((await props.onSubmit(value)) ?? null)
    } catch (reason) {
      setError(toApiError(reason))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <h2 className="mb-3 text-lg font-semibold">{props.title}</h2>
      <form onSubmit={submit} noValidate>
        <label htmlFor={field} className="mb-1 block text-sm text-muted">
          Identificador da remessa
        </label>
        <div className="flex gap-2">
          <Input
            id={field}
            value={value}
            maxLength={64}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={error?.kind === 'invalid'}
            onChange={(event) => setValue(event.target.value)}
          />
          <Button type="submit" disabled={busy}>
            {props.action}
          </Button>
        </div>
      </form>
      <div className="mt-3 empty:hidden">
        {error && <ErrorAlert error={error} onSignIn={props.onSignIn} />}
        {notice && <Alert tone="warning">{notice}</Alert>}
      </div>
    </Card>
  )
}
