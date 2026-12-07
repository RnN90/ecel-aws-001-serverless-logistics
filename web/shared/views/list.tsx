import { useCallback, useEffect, useState } from 'react'
import { type Api, type ApiError } from '../api'
import type { Page } from '../contract'
import { Button, Card, StatusBadge } from '../ui'
import { ErrorAlert, toApiError } from '../ui/error'

export function ListView({ api, onSignIn }: { api: Api; onSignIn: () => void }) {
  // Um token por página visitada; a primeira não tem token. O backend só avança, então voltar reusa a pilha.
  const [tokens, setTokens] = useState<(string | undefined)[]>([undefined])
  const [page, setPage] = useState<Page | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const token = tokens.at(-1)

  useEffect(() => {
    let active = true
    setLoading(true)
    setError(null)
    api
      .list(token)
      .then((result) => active && setPage(result))
      .catch((reason: unknown) => active && setError(toApiError(reason)))
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [api, token, reload])

  const restart = useCallback(() => {
    setTokens([undefined])
    setReload((value) => value + 1)
  }, [])

  return (
    <Card aria-busy={loading}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Remessas</h2>
          <p className="text-sm text-muted">
            Em ordem de identificador. Remessas recém-enviadas podem levar alguns segundos para aparecer.
          </p>
        </div>
        <Button variant="outline" onClick={restart} disabled={loading}>
          Atualizar
        </Button>
      </div>
      {error && <ErrorAlert error={error} onRetry={restart} onSignIn={onSignIn} />}
      {!error && !page && <p role="status">Carregando remessas…</p>}
      {!error && page && page.shipments.length === 0 && <p>Nenhuma remessa nesta página.</p>}
      {!error && page && page.shipments.length > 0 && (
        <table className="w-full text-left text-sm">
          <thead className="text-muted">
            <tr className="border-b border-border">
              <th scope="col" className="py-2 font-medium">Identificador</th>
              <th scope="col" className="py-2 font-medium">Estado</th>
            </tr>
          </thead>
          <tbody>
            {page.shipments.map((item) => (
              <tr key={item.shipment_id} className="border-b border-border last:border-0">
                <td className="py-3 pr-3 break-all">
                  <a className="font-mono text-primary underline" href={`#/shipments/${item.shipment_id}`}>
                    {item.shipment_id}
                  </a>
                </td>
                <td className="py-3 whitespace-nowrap">
                  <StatusBadge status={item.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <nav aria-label="Paginação" className="mt-4 flex items-center justify-between gap-3">
        <Button
          variant="outline"
          disabled={loading || tokens.length === 1}
          onClick={() => setTokens((current) => current.slice(0, -1))}
        >
          Anterior
        </Button>
        <span className="text-sm text-muted">Página {tokens.length}</span>
        <Button
          variant="outline"
          disabled={loading || !!error || !page?.next_token}
          onClick={() => page?.next_token && setTokens((current) => [...current, page.next_token!])}
        >
          Próxima
        </Button>
      </nav>
    </Card>
  )
}
