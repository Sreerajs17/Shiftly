import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { federation } from '@module-federation/vite'

export default defineConfig({
  base: '/mfe/leave/',
  plugins: [react(), federation({
    name: 'leave',
    filename: 'remoteEntry.js',
    exposes: { './App': './src/App.jsx' },
    shared: { react: { singleton: true }, 'react-dom': { singleton: true } },
    dts: false,
  })],
  build: { target: 'esnext', outDir: '../dist/mfe/leave', emptyOutDir: true },
})
