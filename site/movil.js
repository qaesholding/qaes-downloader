'use strict'

const $ = (id) => document.getElementById(id)
const key = 'qaes.public-links'
const limit = 12
let active = null
let fileUrl = null
let links = []
let canPersist = true

function parseLink(value) {
  try {
    const url = new URL(value.trim())
    if (
      url.protocol !== 'https:' ||
      url.username ||
      url.password ||
      !url.hostname.includes('.') ||
      url.href.length > 4096
    )
      return null
    return url
  } catch {
    return null
  }
}
function say(id, text) {
  $(id).textContent = text
  $(id).hidden = !text
}

try {
  const raw = JSON.parse(localStorage.getItem(key) || '[]')
  if (Array.isArray(raw))
    links = raw.filter((item) => typeof item === 'string' && parseLink(item)).slice(0, limit)
} catch {
  canPersist = false
}

function persist() {
  try {
    localStorage.setItem(key, JSON.stringify(links))
    canPersist = true
  } catch {
    canPersist = false
  }
  render()
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    say('listStatus', text.includes('\n') ? 'Enlaces copiados.' : 'Enlace copiado.')
  } catch {
    $('manual').value = text
    $('manual').hidden = false
    $('manual').focus()
    $('manual').select()
    say('listStatus', 'Copia el texto seleccionado.')
  }
}
function action(icon, label, callback) {
  const button = document.createElement('button')
  button.type = 'button'
  button.setAttribute('aria-label', label)
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
  const use = document.createElementNS(svg.namespaceURI, 'use')
  svg.setAttribute('class', 'line')
  svg.setAttribute('aria-hidden', 'true')
  use.setAttribute('href', '#' + icon)
  svg.append(use)
  button.append(svg)
  button.onclick = callback
  return button
}
function render() {
  $('manual').hidden = true
  $('manual').value = ''
  $('empty').hidden = !!links.length
  $('export').hidden = !links.length
  $('share').hidden = typeof navigator.share !== 'function'
  $('total').textContent = links.length + '/' + limit
  say(
    'listStatus',
    canPersist ? '' : 'El navegador no permite guardar enlaces. Copia los que necesites antes de salir.',
  )
  $('links').replaceChildren(
    ...links.map((href, index) => {
      const url = new URL(href)
      const li = document.createElement('li')
      const info = document.createElement('button')
      info.className = 'reuse'
      info.type = 'button'
      info.title = 'Volver a usar este enlace'
      info.onclick = () => {
        if (active) return
        $('link').value = href
        update()
        $('link').focus()
      }
      const domain = document.createElement('b')
      const path = document.createElement('span')
      domain.textContent = url.hostname.replace(/^www\./, '')
      path.textContent = url.pathname + url.search
      info.append(domain, path)
      const name = domain.textContent + ' ' + (index + 1)
      li.append(
        info,
        action('copy', 'Copiar ' + name, () => copy(href)),
        action('trash', 'Quitar ' + name, () => {
          links.splice(index, 1)
          persist()
          say('message', '')
        }),
      )
      return li
    }),
  )
}
$('copyAll').onclick = () => copy(links.join('\n'))
$('share').onclick = async () => {
  try {
    await navigator.share({ text: links.join('\n') })
  } catch (err) {
    if (err.name !== 'AbortError') say('listStatus', 'No se pudo compartir. Pulsa Copiar todos.')
  }
}
let selected = 'mp4'
let tempSlot
const choices = { mp4: [240, 360, 480, 720, 1080], mp3: [128, 192, 256, 320] }
const previous = { mp4: 0, mp3: 0 }

async function releaseTemp(slot) {
  if (slot) await slot.folder.removeEntry(slot.name).catch(() => {})
}
function resetDownload() {
  if (fileUrl) URL.revokeObjectURL(fileUrl)
  fileUrl = null
  const old = tempSlot
  tempSlot = null
  releaseTemp(old)
  for (const id of ['fileSave', 'original']) {
    $(id).hidden = true
    $(id).removeAttribute('href')
  }
  $('networks').classList.remove('attention')
  say('message', '')
}

function setFormat(format) {
  selected = format
  resetDownload()
  for (const name of Object.keys(choices)) $(name).setAttribute('aria-pressed', String(name === selected))
  const suffix = format === 'mp4' ? 'p' : ' kbps'
  $('quality').replaceChildren(
    new Option('Original', '0'),
    ...choices[format].map((q) => new Option(q + suffix, String(q))),
  )
  $('quality').value = String(previous[format])
}
function update() {
  resetDownload()
  const path = parseLink($('link').value)?.pathname || ''
  if (/\.(mp3|m4a|wav|aac|ogg|flac)$/i.test(path)) setFormat('mp3')
}
$('link').oninput = update
$('mp4').onclick = () => setFormat('mp4')
$('mp3').onclick = () => setFormat('mp3')
$('quality').onchange = () => {
  previous[selected] = Number($('quality').value)
  resetDownload()
}
$('paste').onclick = async () => {
  try {
    $('link').value = (await navigator.clipboard.readText()).trim()
    update()
  } catch {
    $('link').focus()
    say('message', 'Mantén pulsado el campo y elige Pegar.')
  }
}
$('cancel').onclick = () => active?.abort()
$('bookmark').onclick = () => {
  const url = parseLink($('link').value)
  if (!url) return say('message', 'Pega un enlace público que empiece por https://')
  if (links.includes(url.href)) return say('message', 'Ya guardaste este enlace.')
  if (links.length >= limit) return say('message', 'Quita uno de los 12 enlaces guardados para añadir otro.')
  links.unshift(url.href)
  persist()
  if (canPersist) say('message', 'Enlace guardado en este dispositivo.')
}
async function temporaryStorage() {
  if (!navigator.storage?.getDirectory) return
  try {
    const root = await navigator.storage.getDirectory()
    const folder = await root.getDirectoryHandle('qaes-media', { create: true })
    const name = Date.now() + '-' + crypto.randomUUID()
    for await (const entry of folder.keys()) {
      if (/^\d{13}-[\da-f-]+$/.test(entry) && Date.now() - Number(entry.split('-')[0]) > 86400000) {
        await folder.removeEntry(entry).catch(() => {})
      }
    }
    const handle = await folder.getFileHandle(name, { create: true })
    if (!handle.createWritable) {
      await folder.removeEntry(name)
      return
    }
    return { folder, name, handle, writer: await handle.createWritable() }
  } catch {
    return
  }
}
async function receive(response, signal) {
  const type =
    response.headers.get('content-type')?.split(';')[0]?.trim()?.toLowerCase() || 'application/octet-stream'
  if (!/^(audio|video)\/|^application\/(mp4|ogg|octet-stream)$/.test(type) || !response.body)
    throw Error('source')
  const length = Number(response.headers.get('content-length'))
  const reader = response.body.getReader()
  tempSlot = await temporaryStorage()
  const writer = tempSlot?.writer
  const chunks = []
  let bytes = 0
  let last = 0
  try {
    for (;;) {
      if (signal.aborted) throw Error('cancel')
      const part = await reader.read()
      if (part.done) break
      bytes += part.value.byteLength
      if (writer) await writer.write(part.value)
      else chunks.push(part.value)
      if (Date.now() - last > 240) {
        const progress = length
          ? Math.min(100, Math.round((bytes * 100) / length)) + ' %'
          : (bytes / 1048576).toFixed(1) + ' MB'
        say('message', 'Recibiendo archivo · ' + progress)
        last = Date.now()
      }
    }
    if (!bytes) throw Error('empty')
    if (writer) {
      await writer.close()
      const localFile = await tempSlot.handle.getFile()
      return localFile.slice(0, bytes, type)
    }
    return new Blob(chunks, { type })
  } catch (err) {
    await writer?.abort().catch(() => {})
    await reader.cancel().catch(() => {})
    throw err
  }
}
function convert(file, format, quality, signal) {
  return new Promise((resolve, reject) => {
    const worker = new Worker('convert.js')
    const end = (error, output) => {
      worker.terminate()
      signal.removeEventListener('abort', cancel)
      if (error) reject(error)
      else resolve(output)
    }
    const cancel = () => end(Error('cancel'))
    signal.addEventListener('abort', cancel, { once: true })
    worker.onmessage = ({ data }) => {
      if (data.error) return end(Error(data.error))
      if (data.bytes)
        return end(null, new Blob([data.bytes], { type: format === 'mp4' ? 'video/mp4' : 'audio/mpeg' }))
      say('message', 'Convirtiendo en el celular · ' + data.percent + ' %')
    }
    worker.onerror = () => end(Error('No se pudo iniciar el conversor en este navegador.'))
    worker.postMessage({ file, format, quality })
  })
}

function fallback() {
  $('networks').classList.add('attention')
  if (!$('androidApp').hidden) {
    say('message', 'Abre la app de Android y pega allí el enlace para descargar esta publicación.')
  } else {
    say(
      'message',
      'Este sitio requiere la conexión por Wi-Fi con tu computadora. Copia el enlace y sigue los pasos de abajo.',
    )
    $('wifiGuide').open = true
  }
}

async function prepareFile(url) {
  if (!window.publicMedia.kind(url)) return fallback()
  const task = new AbortController()
  const format = selected
  const quality = Number($('quality').value)
  const busy = (value) => {
    for (const id of ['link', 'paste', 'mp3', 'mp4', 'quality', 'bookmark']) $(id).disabled = value
    $('submit').hidden = value
    $('cancel').hidden = !value
  }
  active = task
  busy(true)
  say('message', 'Buscando el archivo…')
  try {
    const resolved = await window.publicMedia.resolve(url, task.signal)
    const response = await window.publicMedia.get(resolved, task.signal)
    const file = await receive(response, task.signal)
    const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer())
    const header = String.fromCharCode(...bytes)
    const mp4 = header.slice(4, 8) === 'ftyp' && !file.type.startsWith('audio/') && !header.endsWith('M4A ')
    const mp3 = header.startsWith('ID3') || (bytes[0] === 255 && (bytes[1] & 230) === 226)
    if (task.signal.aborted) throw Error('cancel')
    let output = file
    if (quality || !(format === 'mp4' ? mp4 : mp3)) {
      say('message', 'Cargando el conversor local… Mantén abierta la app.')
      output = await convert(file, format, quality || (format === 'mp3' ? 192 : 1080), task.signal)
    }
    if (task.signal.aborted) throw Error('cancel')
    fileUrl = URL.createObjectURL(output)
    $('fileSave').href = fileUrl
    $('fileSave').download = 'QaesDownloader.' + format
    const size =
      output.size < 104858
        ? Math.ceil(output.size / 1024) + ' KB'
        : (output.size / 1048576).toFixed(1) + ' MB'
    $('fileSave').textContent = 'Guardar ' + format.toUpperCase() + ' · ' + size
    $('fileSave').hidden = false
    say('message', 'Archivo listo. Si se abre el reproductor, usa Compartir para guardarlo.')
  } catch (err) {
    const aborted = task.signal.aborted
    task.abort()
    resetDownload()
    if (aborted) return say('message', 'Descarga cancelada.')
    if (err.name === 'QuotaExceededError')
      return say('message', 'Libera espacio de almacenamiento e inténtalo de nuevo.')
    if (window.publicMedia.kind(url) !== 'file') return fallback()
    say(
      'message',
      /^No se pudo|^El navegador/.test(err.message)
        ? err.message
        : 'El sitio no permite preparar este archivo desde el navegador. Prueba en la app o abre el original.',
    )
    $('original').href = url.href
    $('original').hidden = false
  } finally {
    active = null
    busy(false)
  }
}

$('androidApp').hidden = !/Android/i.test(navigator.userAgent)
$('mediaForm').onsubmit = async (event) => {
  event.preventDefault()
  if (active) return
  resetDownload()
  const url = parseLink($('link').value)
  if (!url) return say('message', 'Pega un enlace público que empiece por https://')
  await prepareFile(url)
}
window.addEventListener('pagehide', (event) => {
  if (!event.persisted) {
    active?.abort()
    resetDownload()
  }
})
render()
setFormat('mp4')
