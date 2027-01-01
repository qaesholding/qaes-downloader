'use strict'

const nonce = location.hash.slice(1)
const sender = window.opener
const statusText = document.getElementById('status')
const share = document.getElementById('share')
const save = document.getElementById('save')
const back = document.getElementById('back')
const fileName = document.getElementById('fileName')
const retry = 'Vuelve a la pestaña de la descarga y guarda el MP4 en Archivos. Ábrelo allí y toca Compartir y luego Guardar video.'
let video = null
let objectURL = null
let timer = null

history.replaceState(null, '', location.pathname)

function fromLocalNetwork(origin) {
  try {
    const url = new URL(origin)
    if (url.origin !== origin || url.protocol !== 'http:' || Number(url.port) < 1024) return false
    if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(url.hostname)) return false
    const [a, b] = url.hostname.split('.').map(Number)
    return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168)
      || (url.hostname === '127.0.0.1' && location.hostname === '127.0.0.1')
  } catch {
    return false
  }
}

async function isVideo(file) {
  if (!(file instanceof File) || file.type !== 'video/mp4' || file.size < 24) return false
  if (!/^[\p{L}\p{N}_-][\p{L}\p{N} _()-]{0,119}\.mp4$/iu.test(file.name)) return false
  // Read only the ISO base media header, even for very large files.
  const bytes = new Uint8Array(await file.slice(0, 16).arrayBuffer())
  const length = new DataView(bytes.buffer).getUint32(0)
  const box = String.fromCharCode(...bytes.slice(4, 8))
  const brand = String.fromCharCode(...bytes.slice(8, 12))
  return box === 'ftyp' && length >= 16 && length % 4 === 0 && length <= file.size - 8
    && /^(isom|iso[2-9]|avc1|mp4[12]|M4V )$/.test(brand)
}

function stopWaiting() {
  clearInterval(timer)
  window.removeEventListener('message', receive)
  window.removeEventListener('messageerror', transferError)
}

function fail(message) {
  stopWaiting()
  statusText.textContent = message + ' ' + retry
}

function transferError(event) {
  if (event.source === sender && fromLocalNetwork(event.origin)) {
    fail('Tu navegador no pudo recibir el video.')
  }
}

function showAlternative() {
  statusText.textContent = objectURL
    ? 'Descarga el MP4 en Archivos. Ábrelo allí y toca Compartir y luego Guardar video.'
    : retry
}

async function receive(event) {
  if (event.source !== sender || sender !== window.opener || !fromLocalNetwork(event.origin)) return
  const message = event.data
  if (!message || message.nonce !== nonce) return
  if (message.type === 'qaes-error') return fail('No se pudo transferir el video. Revisa el Wi-Fi y el espacio disponible.')
  if (message.type !== 'qaes-file') return
  stopWaiting()
  try {
    if (!(await isVideo(message.file))) return fail('El archivo recibido no es un MP4 compatible.')
  } catch {
    return fail('No se pudo leer el archivo en este dispositivo.')
  }
  video = message.file
  fileName.textContent = video.name
  fileName.hidden = false
  try {
    objectURL = URL.createObjectURL(video)
    save.href = objectURL
    save.download = video.name
    save.hidden = false
  } catch {
    // Native file sharing may still be available.
  }
  try {
    if (navigator.share && navigator.canShare?.({files: [video]})) {
      share.hidden = false
      statusText.textContent = 'Toca Compartir y elige «Guardar video» para añadirlo a Fotos.'
      return
    }
  } catch {
    // Use the download action when the browser cannot share this file.
  }
  showAlternative()
}

share.onclick = async () => {
  if (!video || share.disabled) return
  share.disabled = true
  try {
    await navigator.share({files: [video]})
    statusText.textContent = 'Si elegiste «Guardar video», busca el video en Fotos.'
  } catch (error) {
    if (error.name === 'AbortError') {
      statusText.textContent = 'Se canceló la acción. Puedes volver a tocar Compartir y elegir «Guardar video».'
    } else {
      showAlternative()
    }
  } finally {
    share.disabled = false
  }
}

back.onclick = () => {
  window.close()
  statusText.textContent = 'Vuelve a la pestaña de QaesDownloader que abriste con el código QR.'
}

window.addEventListener('pagehide', event => {
  if (event.persisted) return
  stopWaiting()
  if (objectURL) URL.revokeObjectURL(objectURL)
  video = null
})

if (!sender || sender.closed || !/^[a-f0-9]{32}$/i.test(nonce)) {
  statusText.textContent = 'Abre esta pantalla desde el botón para guardar en Fotos de la descarga por Wi-Fi.'
  back.textContent = 'Cerrar pestaña'
} else {
  window.addEventListener('message', receive)
  window.addEventListener('messageerror', transferError)
  timer = setInterval(() => {
    if (sender.closed) fail('Se cerró la pestaña de la descarga.')
  }, 2000)
  // The opener has a dynamic LAN address. Only the readiness signal uses "*".
  sender.postMessage({type: 'qaes-ready', nonce}, '*')
}
