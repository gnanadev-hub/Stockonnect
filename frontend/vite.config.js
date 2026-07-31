import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    allowedHosts: true,
    proxy: {
      // REST API routes
      '/api': {
        target: 'http://localhost:5000',
        changeOrigin: true,
      },
      // Socket.IO — must proxy with WebSocket upgrade support
      '/socket.io': {
        target: 'http://localhost:5000',
        changeOrigin: true,
        ws: true,            // enable WebSocket upgrade
      },
    },
  },
})
