import { beforeEach, expect, test } from 'bun:test'
import { Api, ApiError } from '../api'
import { parseConfig } from '../config'
import { newEvent } from '../contract'
import { SessionExpired } from '../session'
import { confirm, PendingEvents } from '../submission'
import { FakeBackend } from './fake-backend'

let backend: FakeBackend
let clock: number
let waits: number[]
let api: Api
const wait = async (ms: number) => {
  waits.push(ms)
  clock += ms
}
const status = (code: number) => () => new Response(null, { status: code })
const kind = (promise: Promise<unknown>) =>
  promise.then(
    () => 'ok',
    (error: unknown) => (error as ApiError).kind,
  )

beforeEach(() => {
  backend = new FakeBackend()
  clock = 0
  waits = []
  api = new Api(backend, 'https://api.example/lab', '/shipment-events', wait)
})

test('retry do POST reenvia o corpo byte a byte', async () => {
  backend.queue = [status(503), () => new TypeError('rede')]
  await api.submit(newEvent('a', 1))
  const posts = backend.posts()
  expect(posts).toHaveLength(3)
  expect(new Set(posts).size).toBe(1)
  expect(waits).toEqual([1_000, 2_000])
})

test('throttling é repetido até o limite e depois informado', async () => {
  backend.queue = [status(429), status(429), status(429)]
  expect(await kind(api.list())).toBe('throttled')
  expect(backend.requests).toHaveLength(3)
})

test('400, 401 e 403 não são repetidos', async () => {
  for (const [code, expected] of [[400, 'invalid'], [401, 'session'], [403, 'forbidden']] as const) {
    backend.requests = []
    backend.queue = [status(code)]
    expect(await kind(api.submit(newEvent('a', 1)))).toBe(expected)
    expect(backend.requests).toHaveLength(1)
  }
})

test('sessão expirada não é repetida', async () => {
  backend.queue = [() => new SessionExpired()]
  expect(await kind(api.list())).toBe('session')
  expect(backend.requests).toHaveLength(1)
})

test('resposta 200 fora do contrato vira indisponibilidade', async () => {
  backend.queue = [() => new Response('<html>')]
  backend.queue.push(...backend.queue, ...backend.queue)
  expect(await kind(api.list())).toBe('unavailable')
})

test('identificador inválido não chega à API', async () => {
  expect(await kind(api.shipment('../x'))).toBe('invalid')
  expect(backend.requests).toHaveLength(0)
})

test('confirma quando o evento aparece no histórico', async () => {
  const event = newEvent('a', 1)
  backend.queue = [status(404), status(503), () => void backend.apply(event)]
  expect((await confirm(api, event, wait, () => clock)).kind).toBe('confirmed')
  expect(waits).toEqual([1_000, 2_000])
})

test('sequência ocupada por outro evento é conflito imediato', async () => {
  backend.apply(newEvent('a', 1))
  expect((await confirm(api, newEvent('a', 1), wait, () => clock)).kind).toBe('conflict')
  expect(waits).toEqual([])
})

test('polling para em até 30 s sem confirmar', async () => {
  expect((await confirm(api, newEvent('a', 1), wait, () => clock)).kind).toBe('unconfirmed')
  expect(clock).toBeLessThanOrEqual(30_000)
  expect(waits).toEqual([1_000, 2_000, 4_000, 8_000, 8_000])
})

test('polling interrompe quando a sessão expira', async () => {
  backend.queue = [() => new SessionExpired()]
  expect(await kind(confirm(api, newEvent('a', 1), wait, () => clock))).toBe('session')
})

test('evento pendente é restaurado idêntico, isolado por LAB, ciclo e usuário e validado', () => {
  const event = newEvent('a', 1)
  const lab = { lab_id: 'aws-001', api_url: 'https://ciclo-1.example' }
  const pending = new PendingEvents(lab, 'u1')
  pending.set(event)
  expect(JSON.stringify(new PendingEvents(lab, 'u1').get('a'))).toBe(JSON.stringify(event))
  expect(new PendingEvents({ ...lab, lab_id: 'azure-001' }, 'u1').get('a')).toBeNull()
  expect(new PendingEvents({ ...lab, api_url: 'https://ciclo-2.example' }, 'u1').get('a')).toBeNull()
  expect(new PendingEvents(lab, 'u2').get('a')).toBeNull()
  new PendingEvents(lab, 'u2').clearAll()
  expect(sessionStorage.length).toBe(1)
  const [key] = Object.keys(sessionStorage)
  expect(sessionStorage.getItem(key!)).toBe(JSON.stringify(event))
  sessionStorage.setItem(key!.replace(/a$/, 'b'), JSON.stringify(event))
  expect(pending.get('b')).toBeNull()
  pending.clearAll()
  expect(pending.get('a')).toBeNull()
})

test('config.json de outro provedor, sem HTTPS ou incompleto é recusado', () => {
  const config = { lab_id: 'aws-001', provider: 'aws', api_url: 'https://x.example/lab', auth: { region: 'r' } }
  expect(parseConfig(config, 'aws', ['region']).lab_id).toBe('aws-001')
  expect(() => parseConfig(config, 'azure', [])).toThrow()
  expect(() => parseConfig({ ...config, api_url: 'http://x.example' }, 'aws', [])).toThrow()
  expect(() => parseConfig({ ...config, lab_id: 'azure-001' }, 'aws', [])).toThrow()
  expect(() => parseConfig(config, 'aws', ['domain'])).toThrow()
  expect(() => parseConfig(null, 'aws', [])).toThrow()
})
