import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  // Nada incrustado en el CSS: la política de seguridad solo admite tipografías servidas como archivo.
  build: { target: 'es2023', assetsInlineLimit: 0, chunkSizeWarningLimit: 700 },
  test: { include: ['src/**/*.test.{ts,tsx}'], environment: 'node', env: { TZ: 'Europe/Madrid' } },
})
