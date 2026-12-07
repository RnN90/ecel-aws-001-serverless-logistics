import { Sha256 } from '@aws-crypto/sha256-js'
import { HttpRequest } from '@smithy/protocol-http'
import { SignatureV4 } from '@smithy/signature-v4'
import { Amplify } from 'aws-amplify'
import { fetchAuthSession, signInWithRedirect, signOut } from 'aws-amplify/auth'
import { cognitoUserPoolsTokenProvider } from 'aws-amplify/auth/cognito'
import 'aws-amplify/auth/enable-oauth-listener'
import { sessionStorage as tabStorage } from 'aws-amplify/utils'
import type { Config } from '../shared/config'
import { type ApiRequest, JSON_HEADERS, type Session, SessionExpired } from '../shared/session'
import type { Provider } from '../shared/start'

export interface Credentials {
  accessKeyId: string
  secretAccessKey: string
  sessionToken?: string
}

/** Assina com o SDK oficial. O navegador define o Host, que já entra na assinatura. */
export async function signedHeaders(
  request: Pick<ApiRequest, 'method' | 'url' | 'body'>,
  credentials: Credentials,
  region: string,
  signingDate?: Date,
): Promise<Record<string, string>> {
  const signer = new SignatureV4({
    service: 'execute-api',
    region,
    credentials,
    sha256: Sha256,
    applyChecksum: false,
  })
  const { headers } = await signer.sign(
    new HttpRequest({
      method: request.method,
      protocol: request.url.protocol,
      hostname: request.url.hostname,
      path: request.url.pathname,
      query: Object.fromEntries(request.url.searchParams),
      headers: { host: request.url.host, ...(request.body === undefined ? {} : JSON_HEADERS) },
      body: request.body,
    }),
    { signingDate },
  )
  const { host: _, ...sent } = headers
  return sent
}

async function createSession(config: Config): Promise<Session> {
  const { region, user_pool_id, client_id, identity_pool_id, domain } = config.auth as Record<string, string>
  const origin = `${location.origin}/`
  // Tokens só nesta aba. As credenciais AWS ficam em memória.
  cognitoUserPoolsTokenProvider.setKeyValueStorage(tabStorage)
  Amplify.configure({
    Auth: {
      Cognito: {
        userPoolId: user_pool_id!,
        userPoolClientId: client_id!,
        identityPoolId: identity_pool_id!,
        allowGuestAccess: false,
        loginWith: {
          oauth: {
            domain: domain!,
            scopes: ['openid'],
            redirectSignIn: [origin],
            redirectSignOut: [origin],
            responseType: 'code',
          },
        },
      },
    },
  })
  return {
    async user() {
      const { tokens } = await fetchAuthSession()
      const { sub, 'cognito:username': name } = tokens?.idToken?.payload ?? {}
      return sub && typeof name === 'string' ? { id: sub, name } : null
    },
    async signIn() {
      // O Amplify recusa um novo login enquanto houver tokens locais, mesmo expirados.
      await cognitoUserPoolsTokenProvider.tokenOrchestrator.clearTokens()
      await signInWithRedirect()
    },
    signOut: () => signOut(),
    async send(request) {
      const { credentials } = await fetchAuthSession()
      // Refresh token recusado volta sem credenciais; falha transitória lança e vira indisponibilidade.
      if (!credentials) throw new SessionExpired()
      return fetch(request.url, {
        method: request.method,
        headers: await signedHeaders(request, credentials, region!),
        body: request.body,
        signal: request.signal,
        credentials: 'omit',
        cache: 'no-store',
      })
    },
  }
}

export const provider: Provider = {
  name: 'aws',
  authFields: ['region', 'user_pool_id', 'client_id', 'identity_pool_id', 'domain'],
  submitPath: '/shipment-events',
  createSession,
}
