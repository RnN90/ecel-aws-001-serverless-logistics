import { createRoot } from 'react-dom/client'
import { Api } from './api'
import { App } from './app'
import { type Config, loadConfig } from './config'
import type { Session } from './session'
import './styles.css'
import { Alert } from './ui'

export interface Provider {
  name: Config['provider']
  authFields: string[]
  submitPath: string
  createSession(config: Config): Promise<Session>
}

export async function start(provider: Provider): Promise<void> {
  const root = createRoot(document.getElementById('root')!)
  try {
    const config = await loadConfig(provider.name, provider.authFields)
    const session = await provider.createSession(config)
    root.render(<App config={config} session={session} api={new Api(session, config.api_url, provider.submitPath)} />)
  } catch {
    root.render(
      <Alert tone="danger" className="m-6">
        Não foi possível iniciar a aplicação deste LAB. Recarregue a página ou confira o Deploy.
      </Alert>,
    )
  }
}
