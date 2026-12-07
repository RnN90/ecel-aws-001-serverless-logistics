import { expect, test } from 'bun:test'
import { signedHeaders } from '../index'

// Credenciais de exemplo da documentação pública da AWS.
const credentials = {
  accessKeyId: 'AKIDEXAMPLE',
  secretAccessKey: 'wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY',
  sessionToken: 'token',
}
const date = new Date('2026-12-07T12:00:00Z')
const sign = (method: 'GET' | 'POST', url: string, body?: string) =>
  signedHeaders({ method, url: new URL(url), body }, credentials, 'us-east-1', date)
const api = 'https://abc.execute-api.us-east-1.amazonaws.com/lab'

test('assina execute-api só com os headers liberados no CORS', async () => {
  const get = await sign('GET', `${api}/shipments?limit=20`)
  expect(Object.keys(get).sort()).toEqual(['authorization', 'x-amz-date', 'x-amz-security-token'])
  expect(get.authorization).toContain('Credential=AKIDEXAMPLE/20261207/us-east-1/execute-api/aws4_request')
  expect(get.authorization).toContain('SignedHeaders=host;x-amz-date;x-amz-security-token')
  const post = await sign('POST', `${api}/shipment-events`, '{}')
  expect(Object.keys(post).sort()).toEqual(['authorization', 'content-type', 'x-amz-date', 'x-amz-security-token'])
})

test('método, caminho, query e corpo entram na assinatura', async () => {
  const signatures = await Promise.all([
    sign('GET', `${api}/shipments?limit=20`),
    sign('GET', `${api}/shipments?limit=21`),
    sign('GET', `${api}/shipments/a?limit=20`),
    sign('POST', `${api}/shipment-events`, '{"a":1}'),
    sign('POST', `${api}/shipment-events`, '{"a":2}'),
  ])
  expect(new Set(signatures.map((item) => item.authorization)).size).toBe(5)
})
