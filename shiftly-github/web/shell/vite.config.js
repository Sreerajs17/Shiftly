import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { federation } from '@module-federation/vite'

const remote = (name) => ({ type: 'module', name, entry: `/mfe/${name}/remoteEntry.js` })

export default defineConfig({
  plugins: [react(), federation({
    name: 'shell',
    remotes: { shifts: remote('shifts'), leave: remote('leave'), expenses: remote('expenses') },
    shared: { react: { singleton: true }, 'react-dom': { singleton: true } },
    dts: false,
  })],
  build: { target: 'esnext', outDir: '../dist', emptyOutDir: true },
})
