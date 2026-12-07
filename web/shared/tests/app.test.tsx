import { beforeEach, expect, test } from 'bun:test'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { Api } from '../api'
import { App } from '../app'
import type { Config } from '../config'
import { newEvent } from '../contract'
import { SessionExpired } from '../session'
import { PendingEvents } from '../submission'
import { FakeBackend } from './fake-backend'

const config: Config = { lab_id: 'aws-001', provider: 'aws', api_url: 'https://api.example', auth: {} }
let backend: FakeBackend

const open = (hash = '') => {
  location.hash = hash
  return render(
    <App config={config} session={backend} api={new Api(backend, config.api_url, '/events', async () => {})} />,
  )
}
const button = (name: string | RegExp) => screen.findByRole('button', { name })
const fill = async (title: string, value: string, action: string) => {
  const card = (await screen.findByRole('heading', { name: title })).closest('section')!
  fireEvent.change(within(card).getByRole('textbox'), { target: { value } })
  fireEvent.click(within(card).getByRole('button', { name: action }))
}

beforeEach(() => {
  backend = new FakeBackend()
})

test('sem sessão mostra o LAB e só a entrada, sem chamar a API', async () => {
  backend.name = null
  open()
  fireEvent.click(await button('Entrar'))
  expect(backend.signIns).toBe(1)
  expect(backend.requests).toHaveLength(0)
  expect(screen.getByText('AWS · LAB AWS-001')).toBeTruthy()
})

test('sair encerra a sessão e descarta eventos pendentes', async () => {
  const pending = new PendingEvents(config, 'aluno-id')
  pending.set(newEvent('a', 1))
  open()
  fireEvent.click(await button('Sair'))
  expect(backend.signOuts).toBe(1)
  expect(pending.get('a')).toBeNull()
  expect(await button('Entrar')).toBeTruthy()
})

test('outro usuário na mesma aba não vê nem reenvia o evento pendente', async () => {
  backend.apply(newEvent('a', 1))
  const other = new PendingEvents(config, 'outra-pessoa')
  other.set(newEvent('a', 2))
  open('#/shipments/a')
  expect(await button('Registrar: Em trânsito')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Reenviar/ })).toBeNull()
  expect(backend.posts()).toHaveLength(0)
  fireEvent.click(await button('Sair'))
  expect(other.get('a')).not.toBeNull()
})

test('pagina para frente e para trás', async () => {
  for (let index = 10; index < 35; index++) backend.apply(newEvent(`s${index}`, 1))
  open()
  expect(await screen.findByText('s29')).toBeTruthy()
  expect(screen.queryByText('s30')).toBeNull()
  fireEvent.click(await button('Próxima'))
  expect(await screen.findByText('s34')).toBeTruthy()
  expect(((await button('Próxima')) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(await button('Anterior'))
  expect(await screen.findByText('s10')).toBeTruthy()
})

test('cria, confirma no histórico e executa as duas transições', async () => {
  open()
  await fill('Nova remessa', 'Hub-01', 'Criar')
  expect(await screen.findByText('Evento confirmado no histórico.')).toBeTruthy()
  fireEvent.click(await button('Registrar: Em trânsito'))
  fireEvent.click(await button('Registrar: Entregue'))
  expect(await screen.findByText('3. Entregue')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Registrar/ })).toBeNull()
  expect(backend.posts().map((body) => JSON.parse(body).sequence)).toEqual([1, 2, 3])
  expect(sessionStorage.length).toBe(0)
})

test('identificador existente não gera envio', async () => {
  backend.apply(newEvent('a', 1))
  open()
  await fill('Nova remessa', 'a', 'Criar')
  expect(await screen.findByText('Já existe uma remessa com este identificador.')).toBeTruthy()
  expect(backend.posts()).toHaveLength(0)
})

test('busca usa a consulta individual e informa remessa inexistente', async () => {
  open()
  await fill('Buscar remessa', 'nada', 'Buscar')
  expect(await screen.findByText(/Remessa não encontrada/)).toBeTruthy()
  expect(backend.requests.some((item) => item.url.pathname === '/shipments/nada')).toBe(true)
})

test('identificador inválido é recusado no formulário', async () => {
  open()
  await fill('Buscar remessa', 'remessa ç', 'Buscar')
  expect(await screen.findByText(/Identificador inválido/)).toBeTruthy()
})

test('disputa pela mesma etapa aparece como conflito', async () => {
  backend.apply(newEvent('a', 1))
  open('#/shipments/a')
  const advance = await button('Registrar: Em trânsito')
  await waitFor(() => expect((advance as HTMLButtonElement).disabled).toBe(false))
  backend.apply(newEvent('a', 2))
  fireEvent.click(advance)
  expect(await screen.findByText(/Outro evento já ocupa esta etapa/)).toBeTruthy()
  expect(await button('Registrar: Entregue')).toBeTruthy()
})

test('sessão expirada no envio preserva o evento, e a volta só verifica antes de reenviar', async () => {
  backend.apply(newEvent('a', 1))
  const first = open('#/shipments/a')
  const advance = await button('Registrar: Em trânsito')
  await waitFor(() => expect((advance as HTMLButtonElement).disabled).toBe(false))
  backend.queue = [() => new SessionExpired()]
  fireEvent.click(advance)
  fireEvent.click(await button('Entrar novamente'))
  expect(backend.signIns).toBe(1)
  const [lost] = backend.posts()
  first.unmount()

  // Retorno do login: a verificação falha por sessão de novo, para expor o reenvio sem esperar o polling.
  backend.queue = [() => new SessionExpired()]
  open('#/shipments/a')
  const resend = await button('Reenviar o mesmo evento')
  expect(backend.posts()).toHaveLength(1)
  fireEvent.click(resend)
  expect(await screen.findByText('Evento confirmado no histórico.')).toBeTruthy()
  expect(backend.posts()).toEqual([lost!, lost!])
})
