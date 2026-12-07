import {
  isIdentifier,
  parseHistory,
  parsePage,
  parseShipment,
  type HistoryEvent,
  type Page,
  type Shipment,
  type ShipmentEvent,
} from './contract'
import { type Session, SessionExpired } from './session'

export type Failure = 'invalid' | 'session' | 'forbidden' | 'not_found' | 'throttled' | 'unavailable'

export class ApiError extends Error {
  constructor(
    readonly kind: Failure,
    readonly code?: string,
  ) {
    super(code ?? kind)
  }
}

export const isRetryable = (error: unknown) =>
  error instanceof ApiError && (error.kind === 'throttled' || error.kind === 'unavailable')

export type Sleep = (ms: number) => Promise<void>
export const sleep: Sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

// Acima dos cold starts medidos na homologação (até 7 s).
const REQUEST_TIMEOUT = 20_000
const RETRY_DELAYS = [1_000, 2_000]
export const PAGE_SIZE = 20

export class Api {
  constructor(
    private readonly session: Session,
    private readonly baseUrl: string,
    private readonly submitPath: string,
    private readonly wait: Sleep = sleep,
  ) {}

  async list(token?: string): Promise<Page> {
    const query = new URLSearchParams({ limit: String(PAGE_SIZE) })
    if (token) query.set('next_token', token)
    return parse(parsePage, await this.read(`/shipments?${query}`))
  }

  async shipment(id: string): Promise<Shipment> {
    const shipment = parse(parseShipment, await this.read(`/shipments/${identifier(id)}`))
    if (shipment.shipment_id !== id) throw new ApiError('unavailable')
    return shipment
  }

  async history(id: string, retry = true): Promise<HistoryEvent[]> {
    return parse(parseHistory, await this.read(`/shipments/${identifier(id)}/events`, retry))
  }

  /** Resolve no 202: o evento foi aceito, mas ainda não há prova de persistência. */
  async submit(event: ShipmentEvent): Promise<void> {
    const body = JSON.stringify(event)
    await this.retrying(() => this.call('POST', this.submitPath, body))
  }

  private async read(path: string, retry = true): Promise<unknown> {
    const call = async () => {
      const response = await this.call('GET', path)
      try {
        return (await response.json()) as unknown
      } catch {
        throw new ApiError('unavailable')
      }
    }
    return retry ? this.retrying(call) : call()
  }

  private async retrying<T>(call: () => Promise<T>): Promise<T> {
    for (const delay of RETRY_DELAYS) {
      try {
        return await call()
      } catch (error) {
        if (!isRetryable(error)) throw error
        await this.wait(delay)
      }
    }
    return call()
  }

  private async call(method: 'GET' | 'POST', path: string, body?: string): Promise<Response> {
    let response: Response
    try {
      response = await this.session.send({
        method,
        url: new URL(this.baseUrl + path),
        body,
        signal: AbortSignal.timeout(REQUEST_TIMEOUT),
      })
    } catch (error) {
      throw new ApiError(error instanceof SessionExpired ? 'session' : 'unavailable')
    }
    if (response.status === (method === 'POST' ? 202 : 200)) return response
    throw await failure(response)
  }
}

function identifier(id: string): string {
  if (!isIdentifier(id)) throw new ApiError('invalid', 'invalid_shipment_id')
  return id
}

function parse<T>(parser: (value: unknown) => T, value: unknown): T {
  try {
    return parser(value)
  } catch {
    throw new ApiError('unavailable')
  }
}

async function failure(response: Response): Promise<ApiError> {
  switch (response.status) {
    case 400: {
      const body = (await response.json().catch(() => null)) as { error?: unknown } | null
      return new ApiError('invalid', typeof body?.error === 'string' ? body.error : undefined)
    }
    case 401:
      return new ApiError('session')
    case 403:
      return new ApiError('forbidden')
    case 404:
      return new ApiError('not_found')
    case 429:
      return new ApiError('throttled')
    default:
      return new ApiError('unavailable')
  }
}
