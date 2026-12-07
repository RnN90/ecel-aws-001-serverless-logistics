import { GlobalRegistrator } from '@happy-dom/global-registrator'
import { afterEach } from 'bun:test'

GlobalRegistrator.register({ url: 'https://lab.example/' })
const { cleanup } = await import('@testing-library/react')

afterEach(() => {
  cleanup()
  sessionStorage.clear()
  location.hash = ''
})
