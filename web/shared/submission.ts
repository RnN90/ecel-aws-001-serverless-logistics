import { type Api, ApiError, isRetryable, type Sleep, sleep } from './api'
import type { Config } from './config'
import { isShipmentEvent, type HistoryEvent, type ShipmentEvent } from './contract'

export type Outcome =
  | { kind: 'confirmed'; events: HistoryEvent[] }
  /** Outro evento ocupa a sequência: reenviar não resolve. */
  | { kind: 'conflict'; events: HistoryEvent[] }
  /** Sem prova de persistência no prazo: verificar ou reenviar o mesmo evento. */
  | { kind: 'unconfirmed' }

const POLL_BUDGET = 30_000
const POLL_DELAYS = [1_000, 2_000, 4_000, 8_000]

/** Procura o evento no histórico por até cerca de 30 s. */
export async function confirm(
  api: Api,
  event: ShipmentEvent,
  wait: Sleep = sleep,
  now: () => number = Date.now,
): Promise<Outcome> {
  const deadline = now() + POLL_BUDGET
  for (let attempt = 0; ; attempt++) {
    try {
      const events = await api.history(event.shipment_id, false)
      const stored = events.find((item) => item.sequence === event.sequence)
      if (stored) return { kind: stored.event_id === event.event_id ? 'confirmed' : 'conflict', events }
    } catch (error) {
      // 404 é o estado normal até o primeiro evento ser processado.
      const pending = error instanceof ApiError && error.kind === 'not_found'
      if (!pending && !isRetryable(error)) throw error
    }
    const delay = POLL_DELAYS[Math.min(attempt, POLL_DELAYS.length - 1)]!
    if (now() + delay > deadline) return { kind: 'unconfirmed' }
    await wait(delay)
  }
}

/**
 * Guarda o evento sem desfecho na aba. Um reload ou novo login retoma o mesmo corpo, com o mesmo event_id e
 * occurred_at: recriar o evento mudaria o digest e geraria conflito. A chave separa LAB, ciclo (a URL da API muda a
 * cada Deploy) e usuário: ninguém retoma o envio de outra pessoa. Só o evento é guardado, nunca credenciais.
 */
export class PendingEvents {
  private readonly prefix: string

  constructor(
    { lab_id, api_url }: Pick<Config, 'lab_id' | 'api_url'>,
    userId: string,
    private readonly storage: Storage = sessionStorage,
  ) {
    this.prefix = `ecel:pending:${JSON.stringify([lab_id, api_url, userId])}:`
  }

  get(shipmentId: string): ShipmentEvent | null {
    try {
      const value: unknown = JSON.parse(this.storage.getItem(this.key(shipmentId)) ?? 'null')
      return isShipmentEvent(value) && value.shipment_id === shipmentId ? value : null
    } catch {
      return null
    }
  }

  set(event: ShipmentEvent): void {
    this.storage.setItem(this.key(event.shipment_id), JSON.stringify(event))
  }

  clear(shipmentId: string): void {
    this.storage.removeItem(this.key(shipmentId))
  }

  clearAll(): void {
    for (const key of Object.keys(this.storage)) if (key.startsWith(this.prefix)) this.storage.removeItem(key)
  }

  private key(shipmentId: string): string {
    return this.prefix + shipmentId
  }
}
