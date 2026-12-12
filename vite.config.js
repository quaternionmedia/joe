import { fileURLToPath } from 'node:url'

const page = path => fileURLToPath(new URL(`./src/${path}`, import.meta.url))

export default {
  root: 'src',
  base: '/joe',
  server: {
    port: 3000,
    proxy: {
      // joe's API. JOE_API_URL moves it: the specs point it at their stand-in,
      // and the walkthrough at a backend of its own.
      '/api': process.env.JOE_API_URL || 'http://localhost:8000',
      // qmcp's human queue, for "Answer by voice". QMCP_URL moves it.
      '/v1': process.env.QMCP_URL || 'http://localhost:3141',
    },
  },
  build: {
    outDir: '../dist',
    rollupOptions: {
      // joe's page, and its Voice window alone.
      input: { index: page('index.html'), voice: page('voice/index.html') },
    },
  },
}
