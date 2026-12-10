/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type ProxyOptions } from 'vite'

// The browser talks to one origin; Vite forwards to the two APIs, so neither needs CORS.
const proxy: Record<string, ProxyOptions> = {
  '/api': {
    target: process.env.INVESTIGATOR_URL ?? 'http://localhost:8000',
    rewrite: (path) => path.replace(/^\/api/, ''),
  },
  '/lab': {
    target: process.env.LAB_URL ?? 'http://localhost:8090',
    rewrite: (path) => path.replace(/^\/lab/, ''),
  },
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy },
  preview: { proxy },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
  },
})
