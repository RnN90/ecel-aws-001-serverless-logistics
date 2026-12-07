// config.json é público, gerado pelo Deploy de cada LAB e nunca contém segredo.
export interface Config {
  lab_id: string
  provider: 'aws' | 'azure'
  api_url: string
  auth: Record<string, string>
}

export function parseConfig(value: unknown, provider: Config['provider'], authFields: string[]): Config {
  const config = value as Config
  const auth = config?.auth
  if (
    config?.provider !== provider ||
    !/^(aws|azure)-\d{3}$/.test(config.lab_id) ||
    !config.lab_id.startsWith(provider) ||
    !/^https:\/\/[a-z0-9.-]+(\/[A-Za-z0-9_-]+)*$/.test(config.api_url) ||
    !authFields.every((field) => typeof auth?.[field] === 'string' && auth[field] !== '')
  )
    throw new TypeError('config.json inválido para este LAB')
  return config
}

export async function loadConfig(provider: Config['provider'], authFields: string[]): Promise<Config> {
  const response = await fetch('/config.json', { cache: 'no-store' })
  if (!response.ok) throw new TypeError('config.json indisponível')
  return parseConfig(await response.json(), provider, authFields)
}
