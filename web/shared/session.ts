export interface ApiRequest {
  method: 'GET' | 'POST'
  url: URL
  body?: string
  signal: AbortSignal
}

export interface User {
  /** Identificador imutável no provedor. O nome é só para exibição. */
  id: string
  name: string
}

/** Limite entre a aplicação comum e a identidade de cada provedor. */
export interface Session {
  /** Quem está autenticado, ou null sem sessão. */
  user(): Promise<User | null>
  signIn(): Promise<void>
  signOut(): Promise<void>
  /** Envia a requisição com a identidade do usuário. Lança SessionExpired quando exige novo login. */
  send(request: ApiRequest): Promise<Response>
}

export class SessionExpired extends Error {}

export const JSON_HEADERS = { 'content-type': 'application/json' }
