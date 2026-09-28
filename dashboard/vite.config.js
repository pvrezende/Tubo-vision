import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import legacy from '@vitejs/plugin-legacy'

export default defineConfig({
  plugins: [
    react(),
    legacy({
      targets: [
        'chrome >= 49',
        'safari >= 10',
        'android >= 5'
      ],
      modernPolyfills: true,
      renderLegacyChunks: true
    })
  ],

  server: {
    host: '0.0.0.0',
    port: 8082
  },

  preview: {
    host: '0.0.0.0',
    port: 8082
  }
})