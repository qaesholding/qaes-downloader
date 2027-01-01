'use strict'

const cacheName = 'qaes-mobile-6'
const shell = [
  '/',
  '/movil.html',
  '/manifest.webmanifest',
  '/install.js',
  '/main.js',
  '/movil.js',
  '/mobile-config.js',
  '/public-media.js',
  '/convert.js',
  '/style.css',
  '/install.css',
  '/movil.css',
  '/brand.svg',
  '/social.svg',
  '/qaes.png',
  '/icon-192.png',
  '/icon-512.png',
  '/icon-maskable.png',
  '/apple-touch-icon.png',
  '/jakarta.woff2',
  '/mobile-qr.svg',
]
self.addEventListener('install', (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(cacheName)
      await cache.addAll(shell.map((path) => new Request(path, { cache: 'reload' })))
      // Apply the new shell on the next navigation, without reloading an active job.
      await self.skipWaiting()
    })(),
  )
})
self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys()
      for (const name of names) {
        if (name.startsWith('qaes-mobile-') && name !== cacheName) await caches.delete(name)
      }
      await self.clients.claim()
    })(),
  )
})
// Only the app's own static resources are eligible for offline use.
self.addEventListener('fetch', (event) => {
  const { request } = event
  const url = new URL(request.url)
  if (
    request.method !== 'GET' ||
    url.origin !== self.location.origin ||
    !shell.includes(url.pathname) ||
    url.search
  )
    return
  event.respondWith(
    (async () => {
      try {
        const response = await fetch(request, { cache: 'no-cache' })
        if (response.ok) return response
      } catch {
        // A saved copy allows access to the local list without a connection.
      }
      const cache = await caches.open(cacheName)
      return (await cache.match(url.pathname)) || Response.error()
    })(),
  )
})
