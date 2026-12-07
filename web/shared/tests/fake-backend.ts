import type { ShipmentEvent } from '../contract'
import { type ApiRequest, type Session } from '../session'

type Reply = Response | Error

export const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status })

/** Backend em memória com as regras do contrato v1: replay idempotente, sequência e recibo por event_id. */
export class FakeBackend implements Session {
  name: string | null = 'aluno'
  requests: ApiRequest[] = []
  applied = new Map<string, ShipmentEvent[]>()
  /** Respostas impostas às próximas chamadas, antes do comportamento normal. */
  queue: ((request: ApiRequest) => Reply | undefined)[] = []
  /** Com false, o POST responde 202 sem aplicar o evento. */
  processing = true
  signIns = 0
  signOuts = 0

  user = async () => (this.name ? { id: `${this.name}-id`, name: this.name } : null)
  signIn = async () => void this.signIns++
  signOut = async () => void this.signOuts++

  posts = () => this.requests.filter((item) => item.method === 'POST').map((item) => item.body!)

  apply(event: ShipmentEvent) {
    const events = this.applied.get(event.shipment_id) ?? []
    if (event.sequence === events.length + 1) this.applied.set(event.shipment_id, [...events, event])
  }

  send = async (request: ApiRequest): Promise<Response> => {
    this.requests.push(request)
    const forced = this.queue.shift()?.(request)
    if (forced instanceof Error) throw forced
    if (forced) return forced
    if (request.method === 'POST') {
      if (this.processing) this.apply(JSON.parse(request.body!) as ShipmentEvent)
      return new Response(null, { status: 202 })
    }
    const [, id, history] = /\/shipments(?:\/([^/]+)(\/events)?)?$/.exec(request.url.pathname) ?? []
    if (!id) return this.list(request.url.searchParams)
    const events = this.applied.get(id)
    if (!events) return json(404, { error: 'shipment_not_found' })
    if (history)
      return json(200, {
        schema_version: 1,
        shipment_id: id,
        events: events.map(({ event_id, sequence, status, occurred_at }) => ({
          event_id,
          sequence,
          status,
          occurred_at,
        })),
      })
    const { sequence, status } = events.at(-1)!
    return json(200, { schema_version: 1, shipment_id: id, status, sequence })
  }

  private list(query: URLSearchParams): Response {
    const limit = Number(query.get('limit'))
    const after = query.get('next_token') ?? ''
    const ids = [...this.applied.keys()].sort().filter((id) => id > after)
    const page = ids.slice(0, limit)
    return json(200, {
      schema_version: 1,
      shipments: page.map((id) => {
        const { sequence, status } = this.applied.get(id)!.at(-1)!
        return { shipment_id: id, status, sequence }
      }),
      next_token: ids.length > limit ? page.at(-1) : null,
    })
  }
}
