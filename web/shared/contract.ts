// Contratos v1, query-v1 e collections-v1. Toda resposta 200 é conferida antes de chegar à tela.
export const STATUSES = ['CREATED', 'IN_TRANSIT', 'DELIVERED'] as const
export type Status = (typeof STATUSES)[number]

export interface Shipment {
  shipment_id: string
  status: Status
  sequence: number
}

export interface HistoryEvent {
  event_id: string
  sequence: number
  status: Status
  occurred_at: string
}

export interface Page {
  shipments: Shipment[]
  next_token: string | null
}

export interface ShipmentEvent extends HistoryEvent {
  schema_version: 1
  event_type: 'shipment.status.updated'
  shipment_id: string
  correlation_id: string
}

const IDENTIFIER = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/
const TOKEN = /^[A-Za-z0-9_-]{1,128}$/
const UTC_SECONDS = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/

export const isIdentifier = (value: unknown): value is string =>
  typeof value === 'string' && IDENTIFIER.test(value)

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

function hasExactly(value: unknown, fields: string[]): value is Record<string, unknown> {
  return isObject(value) && Object.keys(value).sort().join() === [...fields].sort().join()
}

// O contrato liga cada sequência a um único status.
const isState = (value: Record<string, unknown>) =>
  typeof value.sequence === 'number' &&
  value.status !== undefined &&
  STATUSES[value.sequence - 1] === value.status

const invalid = () => new TypeError('Resposta fora do contrato')

function toShipment(value: Record<string, unknown>): Shipment {
  if (!isIdentifier(value.shipment_id) || !isState(value)) throw invalid()
  return {
    shipment_id: value.shipment_id,
    status: value.status as Status,
    sequence: value.sequence as number,
  }
}

export function parseShipment(value: unknown): Shipment {
  if (!hasExactly(value, ['schema_version', 'shipment_id', 'status', 'sequence'])) throw invalid()
  if (value.schema_version !== 1) throw invalid()
  return toShipment(value)
}

export function parsePage(value: unknown): Page {
  if (!hasExactly(value, ['schema_version', 'shipments', 'next_token'])) throw invalid()
  const { schema_version, shipments, next_token } = value
  if (schema_version !== 1 || !Array.isArray(shipments) || shipments.length > 100) throw invalid()
  if (next_token !== null && !(typeof next_token === 'string' && TOKEN.test(next_token)))
    throw invalid()
  return {
    shipments: shipments.map((item) => {
      if (!hasExactly(item, ['shipment_id', 'status', 'sequence'])) throw invalid()
      return toShipment(item)
    }),
    next_token,
  }
}

export function parseHistory(value: unknown): HistoryEvent[] {
  if (!hasExactly(value, ['schema_version', 'shipment_id', 'events'])) throw invalid()
  const { schema_version, shipment_id, events } = value
  if (schema_version !== 1 || !isIdentifier(shipment_id)) throw invalid()
  if (!Array.isArray(events) || events.length < 1 || events.length > STATUSES.length) throw invalid()
  return events.map((item, index) => {
    if (!hasExactly(item, ['event_id', 'sequence', 'status', 'occurred_at'])) throw invalid()
    const { event_id, occurred_at } = item
    if (!isIdentifier(event_id) || !isState(item) || item.sequence !== index + 1) throw invalid()
    if (typeof occurred_at !== 'string' || !UTC_SECONDS.test(occurred_at)) throw invalid()
    return { event_id, sequence: index + 1, status: item.status as Status, occurred_at }
  })
}

/** Cria o evento uma única vez por submissão. Um retry reenvia este objeto sem recriá-lo. */
export function newEvent(shipmentId: string, sequence: number, now = new Date()): ShipmentEvent {
  const status = STATUSES[sequence - 1]
  if (!isIdentifier(shipmentId) || !status) throw new TypeError('Evento fora do contrato')
  return {
    schema_version: 1,
    event_type: 'shipment.status.updated',
    event_id: crypto.randomUUID(),
    shipment_id: shipmentId,
    sequence,
    status,
    occurred_at: now.toISOString().replace(/\.\d{3}Z$/, 'Z'),
    correlation_id: crypto.randomUUID(),
  }
}

export function isShipmentEvent(value: unknown): value is ShipmentEvent {
  return (
    hasExactly(value, [
      'schema_version',
      'event_type',
      'event_id',
      'shipment_id',
      'sequence',
      'status',
      'occurred_at',
      'correlation_id',
    ]) &&
    value.schema_version === 1 &&
    value.event_type === 'shipment.status.updated' &&
    [value.event_id, value.shipment_id, value.correlation_id].every(isIdentifier) &&
    isState(value) &&
    typeof value.occurred_at === 'string' &&
    UTC_SECONDS.test(value.occurred_at)
  )
}
