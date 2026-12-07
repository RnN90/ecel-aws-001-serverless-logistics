import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Sem data: URIs: a CSP só aceita arquivos da própria origem.
  build: { assetsInlineLimit: 0, modulePreload: { polyfill: false }, sourcemap: false },
})
