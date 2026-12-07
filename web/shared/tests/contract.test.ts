import { expect, test } from 'bun:test'
import collections from '../../../contracts/collections-v1/cases.json'
import query from '../../../contracts/query-v1/cases.json'
import created from '../../../contracts/v1/example.json'
import { Api, ApiError } from '../api'
import { isShipmentEvent, newEvent, parseHistory, parsePage, parseShipment } from '../contract'
import { FakeBackend, json } from './fake-backend'

interface Case {
  name: string
  operation?: string
  expect: { http: number; body: unknown }
}

const cases: Case[] = [
  ...(query as Case[]).map((item) => ({ ...item, operation: 'shipment' })),
  ...(collections as Case[]),
]
const parsers: Record<string, (value: unknown) => unknown> = {
  shipment: parseShipment,
  history: parseHistory,
  list: parsePage,
}
const kinds: Record<number, string> = { 400: 'invalid', 404: 'not_found', 503: 'unavailable' }

test('há casos das três operações', () => {
  expect(new Set(cases.map((item) => item.operation))).toEqual(new Set(['shipment', 'history', 'list']))
})

for (const item of cases) {
  test(`contrato ${item.operation}: ${item.name}`, async () => {
    const { http, body } = item.expect
    if (http === 200) {
      expect(() => parsers[item.operation!]!(body)).not.toThrow()
      expect(() => parsers[item.operation!]!({ ...(body as object), extra: 1 })).toThrow()
      return
    }
    const backend = new FakeBackend()
    const reply = () => json(http, body)
    backend.queue = [reply, reply, reply]
    const error = await new Api(backend, 'https://api.example', '/e', async () => {}).list().catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).kind as string).toBe(kinds[http]!)
    if (http === 400) expect((error as ApiError).code).toBe((body as { error: string }).error)
  })
}

test('evento novo tem exatamente os campos e formatos do contrato v1', () => {
  const event = newEvent('Hub-01', 2, new Date('2026-12-07T10:20:30.456Z'))
  expect(Object.keys(event).sort()).toEqual(Object.keys(created).sort())
  expect(event).toMatchObject({ status: 'IN_TRANSIT', sequence: 2, occurred_at: '2026-12-07T10:20:30Z' })
  expect(isShipmentEvent(event)).toBe(true)
  expect(isShipmentEvent(created)).toBe(true)
  expect(isShipmentEvent({ ...event, status: 'DELIVERED' })).toBe(false)
  expect(() => newEvent('-x', 1)).toThrow()
  expect(() => newEvent('x', 4)).toThrow()
})

test('status e sequência incoerentes são recusados', () => {
  expect(() => parseShipment({ schema_version: 1, shipment_id: 'a', status: 'DELIVERED', sequence: 1 })).toThrow()
})
