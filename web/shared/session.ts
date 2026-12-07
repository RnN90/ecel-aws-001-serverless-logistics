export interface ApiRequest {
  method: 'GET' | 'POST'
  url: URL
  body?: string
  signal: AbortSignal
}

/** Limite entre a aplicação comum e a identidade de cada provedor. */
export interface Session {
  /** Nome de quem está autenticado, ou null sem sessão. */
  user(): Promise<string | null>
  signIn(): Promise<void>
  signOut(): Promise<void>
  /** Envia a requisição com a identidade do usuário. Lança SessionExpired quando exige novo login. */
  send(request: ApiRequest): Promise<Response>
}

export class SessionExpired extends Error {}

export const JSON_HEADERS = { 'content-type': 'application/json' }
