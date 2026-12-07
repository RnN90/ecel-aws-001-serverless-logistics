import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { type Api, ApiError } from './api'
import type { Config } from './config'
import { isIdentifier, newEvent } from './contract'
import type { Session, User } from './session'
import { PendingEvents } from './submission'
import { Alert, Button, Card } from './ui'
import { DetailView } from './views/detail'
import { IdentifierForm } from './views/identifier-form'
import { ListView } from './views/list'

const PROVIDER = { aws: 'AWS', azure: 'Microsoft Azure' }

/** Rotas por hash dispensam regras de SPA no servidor. Uma nova seção do LAB entra aqui. */
function useRoute(): string | null {
  const read = () => /^#\/shipments\/([^/]+)$/.exec(location.hash)?.[1] ?? null
  const [id, setId] = useState(read)
  useEffect(() => {
    const update = () => setId(read())
    addEventListener('hashchange', update)
    return () => removeEventListener('hashchange', update)
  }, [])
  return isIdentifier(id) ? id : null
}

export function App({ config, session, api }: { config: Config; session: Session; api: Api }) {
  const [user, setUser] = useState<User | null | undefined>(undefined)
  const [authError, setAuthError] = useState(false)
  const pending = useMemo(() => (user ? new PendingEvents(config, user.id) : null), [config, user])
  const fresh = useRef<string | null>(null)
  const id = useRoute()

  useEffect(() => {
    session.user().then(setUser, () => {
      setAuthError(true)
      setUser(null)
    })
  }, [session])

  const signIn = useCallback(() => {
    session.signIn().catch(() => setAuthError(true))
  }, [session])

  const signOut = () => {
    pending?.clearAll()
    setUser(null)
    session.signOut().catch(() => setAuthError(true))
  }

  const open = (shipmentId: string) => {
    location.hash = `#/shipments/${shipmentId}`
  }

  async function search(shipmentId: string) {
    await api.shipment(shipmentId)
    open(shipmentId)
  }

  async function create(shipmentId: string) {
    if (!pending) return
    // Uma criação sem desfecho é retomada na tela da remessa, com o mesmo evento.
    if (!pending.get(shipmentId)) {
      // Evita mandar para a DLQ um CREATED que já se sabe repetido. A disputa real é detectada no histórico.
      const exists = await api.shipment(shipmentId).then(
        () => true,
        (error: unknown) => {
          if (error instanceof ApiError && error.kind === 'not_found') return false
          throw error
        },
      )
      if (exists) return 'Já existe uma remessa com este identificador.'
      const event = newEvent(shipmentId, 1)
      pending.set(event)
      fresh.current = event.event_id
    }
    open(shipmentId)
  }

  return (
    <div className="mx-auto max-w-4xl px-4 py-6">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-semibold">Serverless Logistics</h1>
          <p className="text-sm text-muted">
            {PROVIDER[config.provider]} · LAB {config.lab_id.toUpperCase()}
          </p>
        </div>
        {user && (
          <div className="flex min-w-0 items-center gap-3">
            <span className="truncate text-sm text-muted">{user.name}</span>
            <Button variant="outline" onClick={signOut}>
              Sair
            </Button>
          </div>
        )}
      </header>
      <main className="grid gap-5">
        {authError && <Alert tone="danger">Não foi possível concluir a autenticação. Tente entrar de novo.</Alert>}
        {user === undefined && <p role="status">Verificando a sessão…</p>}
        {user === null && (
          <Card>
            <h2 className="text-lg font-semibold">Acesse o LAB</h2>
            <p className="mt-1 mb-4 text-sm text-muted">
              Entre com o usuário deste LAB para consultar e movimentar remessas.
            </p>
            <Button onClick={signIn}>Entrar</Button>
          </Card>
        )}
        {pending && id && (
          <DetailView key={id} api={api} id={id} pending={pending} fresh={fresh.current} onSignIn={signIn} />
        )}
        {pending && !id && (
          <>
            <div className="grid gap-5 md:grid-cols-2">
              <IdentifierForm title="Buscar remessa" action="Buscar" onSubmit={search} onSignIn={signIn} />
              <IdentifierForm title="Nova remessa" action="Criar" onSubmit={create} onSignIn={signIn} />
            </div>
            <ListView api={api} onSignIn={signIn} />
          </>
        )}
      </main>
    </div>
  )
}
