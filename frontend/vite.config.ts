import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import {defineConfig, loadEnv} from 'vite'

export default defineConfig(({mode}) => {
  const env = loadEnv(mode, '.', 'RECONCILE_')
  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1',
      strictPort: true,
      fs: {allow: ['.', '../sample_data']},
      proxy: {'/api': env.RECONCILE_API ?? 'http://127.0.0.1:8000'},
    },
  }
})
