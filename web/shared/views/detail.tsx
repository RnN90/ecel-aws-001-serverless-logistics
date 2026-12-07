import { useCallback, useEffect, useRef, useState } from 'react'
import { type Api, type ApiError, isRetryable } from '../api'
import { type HistoryEvent, newEvent, type Shipment, type ShipmentEvent, STATUSES } from '../contract'
import { confirm, type Outcome, type PendingEvents } from '../submission'
import { Alert, Button, Card, STATUS_LABEL, StatusBadge } from '../ui'
import { ErrorAlert, toApiError } from '../ui/error'

type Progress = 'sending' | 'processing' | Outcome['kind']

const formatDate = (value: string) =>
  new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'medium' }).format(new Date(value))

export function DetailView(props: {
  api: Api
  id: string
  pending: PendingEvents
  /** Evento recém-criado pelo formulário: enviar. Qualquer outro pendente só é verificado. */
  fresh: string | null
  onSignIn: () => void
}) {
  const { api, id, pending, fresh, onSignIn } = props
  const [shipment, setShipment] = useState<Shipment | null>(null)
  const [events, setEvents] = useState<HistoryEvent[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const [progress, setProgress] = useState<Progress | null>(null)
  const mounted = useRef(true)
  const working = progress === 'sending' || progress === 'processing'

  // Leituras eventuais podem devolver um estado anterior: a tela mantém a maior sequência já vista.
  const showEvents = useCallback((next: HistoryEvent[]) => {
    setEvents((current) => (next.length >= current.length ? next : current))
    const last = next.at(-1)!
    setShipment((current) =>
      current && current.sequence > last.sequence
        ? current
        : { shipment_id: id, status: last.status, sequence: last.sequence },
    )
  }, [id])

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [current, history] = await Promise.all([api.shipment(id), api.history(id)])
      if (!mounted.current) return
      showEvents(history)
      setShipment((shown) => (shown && shown.sequence > current.sequence ? shown : current))
    } catch (reason) {
      if (mounted.current) setError(toApiError(reason))
    } finally {
      if (mounted.current) setLoading(false)
    }
  }, [api, id, showEvents])

  const process = useCallback(
    async (event: ShipmentEvent, send: boolean) => {
      setError(null)
      try {
        if (send) {
          setProgress('sending')
          try {
            await api.submit(event)
          } catch (reason) {
            // 503, 429 ou rede: o evento pode ter sido aceito, então só o histórico decide.
            if (!isRetryable(reason)) {
              if (toApiError(reason).kind === 'invalid') pending.clear(id)
              throw reason
            }
          }
        }
        if (!mounted.current) return
        setProgress('processing')
        const outcome = await confirm(api, event)
        if (outcome.kind !== 'unconfirmed') pending.clear(id)
        if (!mounted.current) return
        if (outcome.kind !== 'unconfirmed') showEvents(outcome.events)
        setProgress(outcome.kind)
      } catch (reason) {
        if (!mounted.current) return
        setProgress(pending.get(id) ? 'unconfirmed' : null)
        setError(toApiError(reason))
      }
    },
    [api, id, pending, showEvents],
  )

  useEffect(() => {
    mounted.current = true
    const event = pending.get(id)
    if (event) void process(event, event.event_id === fresh)
    // Na criação ainda não há o que consultar; nos demais casos o estado atual aparece junto da verificação.
    if (!event || event.sequence > 1) void load()
    return () => {
      mounted.current = false
    }
  }, [id, fresh, pending, load, process])

  const next = shipment && STATUSES[shipment.sequence]

  function advance() {
    if (!shipment || !next) return
    const event = newEvent(id, shipment.sequence + 1)
    pending.set(event)
    void process(event, true)
  }

  function resume(send: boolean) {
    const event = pending.get(id)
    if (event) void process(event, send)
  }

  return (
    <div className="grid gap-5">
      <a href="#/" className="text-sm text-primary underline">
        Voltar para as remessas
      </a>
      <Card aria-busy={loading || working}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <p className="text-sm text-muted">Remessa</p>
            <h2 className="font-mono text-xl font-semibold break-all">{id}</h2>
          </div>
          {shipment && <StatusBadge status={shipment.status} />}
        </div>
        <div className="mt-4 grid gap-3">
          {progress && <ProgressAlert progress={progress} onResume={resume} />}
          {error && <ErrorAlert error={error} onRetry={working ? undefined : load} onSignIn={onSignIn} />}
          {loading && !shipment && <p role="status">Carregando remessa…</p>}
        </div>
        <div className="mt-4 flex flex-wrap gap-3">
          {next && (
            <Button onClick={advance} disabled={working || loading || progress === 'unconfirmed'}>
              Registrar: {STATUS_LABEL[next]}
            </Button>
          )}
          <Button variant="outline" onClick={load} disabled={working || loading}>
            Atualizar
          </Button>
        </div>
      </Card>
      {events.length > 0 && (
        <Card>
          <h3 className="mb-3 text-lg font-semibold">Histórico</h3>
          <ol className="grid gap-4">
            {events.map((event) => (
              <li key={event.sequence} className="border-l-2 border-border pl-4">
                <p className="font-medium">
                  {event.sequence}. {STATUS_LABEL[event.status]}
                </p>
                <p className="text-sm text-muted">
                  <time dateTime={event.occurred_at}>{formatDate(event.occurred_at)}</time>
                </p>
                <p className="font-mono text-xs break-all text-muted">{event.event_id}</p>
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  )
}

function ProgressAlert({ progress, onResume }: { progress: Progress; onResume: (send: boolean) => void }) {
  switch (progress) {
    case 'sending':
      return <Alert>Enviando evento…</Alert>
    case 'processing':
      return <Alert>Aguardando a confirmação no histórico. Isso pode levar até 30 segundos.</Alert>
    case 'confirmed':
      return <Alert tone="success">Evento confirmado no histórico.</Alert>
    case 'conflict':
      return (
        <Alert tone="warning">
          Outro evento já ocupa esta etapa da remessa. Seu envio não foi aplicado; confira o estado atual.
        </Alert>
      )
    case 'unconfirmed':
      return (
        <Alert tone="warning">
          <p>O evento ainda não foi confirmado. Reenviar é seguro: o mesmo evento não é aplicado duas vezes.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => onResume(false)}>
              Verificar
            </Button>
            <Button variant="outline" onClick={() => onResume(true)}>
              Reenviar o mesmo evento
            </Button>
          </div>
        </Alert>
      )
  }
}
