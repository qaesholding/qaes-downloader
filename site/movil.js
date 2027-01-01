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
      url.href.length > 4096 ||
      url.port ||
      /(?:\.local|\.localhost|\.\d+)$/i.test(url.hostname)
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

const { ios } = window.qaesInstall
const android = /Android/i.test(navigator.userAgent)
const choices = { mp4: [240, 360, 480, 720, 1080], mp3: [128, 192, 256, 320] }
const defaults = { mp4: 1080, mp3: 192 }
const previous = { mp4: null, mp3: null }
let selected = 'mp4'
let tempSlot, photoTask, expiry, photoFile
let currentShare

// Only send recognized public-post hosts to the configured service. Direct
// files, federated sources and saved links stay in the browser.
const cloudHosts = new Set([
  'youtube.com',
  'm.youtube.com',
  'music.youtube.com',
  'youtu.be',
  'instagram.com',
  'tiktok.com',
  'vm.tiktok.com',
  'vt.tiktok.com',
  'facebook.com',
  'm.facebook.com',
  'fb.watch',
  'twitter.com',
  'mobile.twitter.com',
  'x.com',
  'reddit.com',
  'old.reddit.com',
  'v.redd.it',
  'redd.it',
  'vimeo.com',
])
function serviceOrigin(value) {
  if (!value) return ''
  try {
    const origin = new URL(value)
    if (
      origin.protocol === 'https:' &&
      !origin.username &&
      !origin.password &&
      origin.pathname === '/' &&
      !origin.search &&
      !origin.hash
    )
      return origin.origin
  } catch {}
  return ''
}
const endpoint = serviceOrigin(window.qaesEndpoint)
function usesService(url) {
  return Boolean(
    endpoint &&
    url &&
    cloudHosts.has(url.hostname.replace(/^www\./, '')) &&
    window.publicMedia.kind(url) !== 'file',
  )
}

async function releaseTemp(slot) {
  if (slot) await slot.folder.removeEntry(slot.name).catch(() => {})
}

function resetDownload() {
  clearTimeout(expiry)
  photoTask?.abort()
  photoTask = currentShare = photoFile = null
  if (fileUrl) URL.revokeObjectURL(fileUrl)
  fileUrl = null
  const old = tempSlot
  tempSlot = null
  releaseTemp(old)
  for (const id of ['fileSave', 'original']) {
    $(id).hidden = true
    $(id).removeAttribute('href')
  }
  $('instructions').hidden = false
  $('ready').hidden = $('photos').hidden = true
  $('mediaForm').hidden = $('bookmark').hidden = false
  $('networks').classList.remove('attention')
  say('message', '')
  say('fileHelp', '')
}

function jobOptions(url) {
  return { url: url.href, format: selected, quality: Number($('quality').value) || defaults[selected] }
}

function updateOptions(url) {
  $('service').hidden = !usesService(url)
  $('paste').hidden = Boolean($('link').value)
  $('clearLink').hidden = !$('paste').hidden
  $('openAndroid').hidden = !android || !url
  if (android && url) {
    $('openAndroid').href = 'qaesdownloader://prepare?' + new URLSearchParams(jobOptions(url))
  } else $('openAndroid').removeAttribute('href')
}

function setFormat(format) {
  if (active) return
  selected = format
  resetDownload()
  const url = parseLink($('link').value)
  const local = url && !usesService(url) && window.publicMedia.kind(url)
  for (const name of Object.keys(choices)) $(name).setAttribute('aria-pressed', String(name === selected))
  $('kind').textContent = format === 'mp4' ? 'videos' : 'audio'
  $('submitText').textContent = 'Descargar ' + format.toUpperCase()
  const suffix = format === 'mp4' ? 'p' : ' kbps'
  $('quality').replaceChildren(...choices[format].map((q) => new Option(q + suffix, String(q))))
  if (local) $('quality').prepend(new Option('Original', '0'))
  $('quality').value = String(local ? (previous[format] ?? 0) : previous[format] || defaults[format])
  updateOptions(url)
}

function update() {
  const path = parseLink($('link').value)?.pathname || ''
  setFormat(/\.(mp3|m4a|wav|aac|ogg|flac)$/i.test(path) ? 'mp3' : selected)
}

$('link').oninput = update
$('mp4').onclick = () => setFormat('mp4')
$('mp3').onclick = () => setFormat('mp3')
$('quality').onchange = () => {
  previous[selected] = Number($('quality').value)
  resetDownload()
  updateOptions(parseLink($('link').value))
}
$('paste').onclick = async () => {
  try {
    const text = (await navigator.clipboard.readText()).trim()
    if (active) return
    $('link').value = text
    update()
  } catch {
    $('link').focus()
    say('message', 'Mantén pulsado el campo y elige Pegar.')
  }
}
$('clearLink').onclick = $('again').onclick = () => {
  if (active) return
  $('link').value = ''
  update()
  $('link').focus()
}
$('openAndroid').onclick = () => {
  say('message', 'Si no se abre la app, descarga la versión para Android más abajo.')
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
        if (length) $('progress').value = Math.min(100, (bytes * 100) / length)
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
      $('progress').value = data.percent
      say('message', 'Convirtiendo en el celular · ' + data.percent + ' %')
    }
    worker.onerror = () => end(Error('No se pudo iniciar el conversor en este navegador.'))
    worker.postMessage({ file, format, quality })
  })
}

async function prepareLocal(url, task, format, quality) {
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
    $('progress').removeAttribute('value')
    say('message', 'Cargando el conversor local… Mantén abierta la app.')
    output = await convert(file, format, quality || (format === 'mp3' ? 192 : 1080), task.signal)
  }
  if (task.signal.aborted) throw Error('cancel')

  fileUrl = URL.createObjectURL(output)
  const size =
    output.size < 104858 ? Math.ceil(output.size / 1024) + ' KB' : (output.size / 1048576).toFixed(1) + ' MB'
  showFile(fileUrl, 'QaesDownloader.' + format, format, output, size)
}

function fallback(reason) {
  $('networks').classList.add('attention')
  const help = android
    ? 'Prueba en la app de Android o conecta tu computadora.'
    : 'También puedes conectar tu computadora por Wi-Fi.'
  say('message', reason + ' ' + help)
  if (!android) $('wifiGuide').open = true
}

function showFile(href, name, format, local, size) {
  $('instructions').hidden = true
  $('ready').hidden = false
  $('mediaForm').hidden = $('bookmark').hidden = $('openAndroid').hidden = true
  $('fileName').textContent = name
  const save = $('fileSave')
  save.href = href
  save.download = name
  save.textContent = 'Descargar archivo' + (size ? ' · ' + size : '')
  save.hidden = false
  const photos = ios && format === 'mp4' && typeof navigator.share === 'function'
  $('photos').hidden = !photos
  $('photos').disabled = false
  save.classList.toggle('secondary', photos)
  say('message', local ? 'Archivo listo.' : 'Archivo listo. Guárdalo antes de 10 minutos.')
  say(
    'fileHelp',
    photos
      ? 'Para añadirlo a Fotos, toca Guardar en Fotos y elige Guardar video en Compartir.'
      : ios
        ? 'Abre el archivo en Descargas y toca Compartir para guardarlo.'
        : 'Busca el archivo en Descargas.',
  )
  if (photos) currentShare = { local, href }
  if (!local) {
    expiry = setTimeout(() => {
      save.removeAttribute('href')
      save.hidden = true
      if (!photoFile) $('photos').hidden = true
      say('message', 'El enlace caducó. Vuelve a descargar la publicación.')
    }, 600000)
  }
}

// Web Share needs an explicit tap. If preparing the remote MP4 uses up the
// gesture, keep the File locally and ask for a fresh tap before opening Photos.
$('photos').onclick = async () => {
  const source = currentShare
  if (!source || photoTask) return
  const task = new AbortController()
  photoTask = task
  $('photos').disabled = true
  try {
    if (!photoFile) {
      let blob = source.local
      if (!blob) {
        say('fileHelp', 'Preparando el video para Fotos… También puedes descargar el archivo.')
        const response = await fetch(source.href, {
          mode: 'cors',
          credentials: 'omit',
          redirect: 'error',
          referrerPolicy: 'no-referrer',
          cache: 'no-store',
          signal: task.signal,
        })
        if (!response.ok) throw Error('file')
        blob = await response.blob()
      }
      if (task.signal.aborted || !blob.size) throw Error('file')
      photoFile = new File([blob], 'QaesDownloader.mp4', { type: 'video/mp4' })
      if (!source.local) {
        // The full video now lives in this tab. Reuse it even if sharing is
        // dismissed or the remote link expires. resetDownload revokes the URL.
        fileUrl = URL.createObjectURL(photoFile)
        clearTimeout(expiry)
        $('fileSave').href = fileUrl
        $('fileSave').hidden = $('photos').hidden = false
        currentShare = { local: photoFile, href: fileUrl }
        say('message', 'Video listo. Puedes guardarlo mientras esta pestaña siga abierta.')
      }
      if (!source.local && !navigator.userActivation?.isActive) {
        say('fileHelp', 'Listo. Vuelve a tocar Guardar en Fotos y elige Guardar video en Compartir.')
        return
      }
    }
    const data = { files: [photoFile] }
    if (navigator.canShare && !navigator.canShare(data)) throw Error('share')
    await navigator.share(data)
    if (!task.signal.aborted) say('fileHelp', 'Si elegiste Guardar video, búscalo en Fotos.')
  } catch (err) {
    if (!task.signal.aborted)
      say(
        'fileHelp',
        err.name === 'AbortError'
          ? 'Puedes volver a abrir Compartir cuando quieras.'
          : 'Usa Descargar archivo. Abre el video en Archivos y toca Compartir → Guardar video.',
      )
  } finally {
    if (photoTask === task) {
      photoTask = null
      $('photos').disabled = false
    }
  }
}

class ServiceError extends Error {}
class RetryStatus extends Error {
  constructor(response) {
    super('Temporary status error')
    const seconds = Number(response.headers.get('Retry-After'))
    this.delay = Number.isFinite(seconds) && seconds > 0 ? Math.min(60, seconds) * 1000 : 0
  }
}
async function request(path, { job, payload, signal } = {}) {
  const controller = new AbortController()
  let stop, timeout
  // Abort the fetch and unblock the UI even when a browser stalls while
  // reading the response body. Late responses cannot update the view.
  const deadline = new Promise((_, reject) => {
    stop = () => {
      controller.abort()
      reject(new DOMException('Request interrupted', 'AbortError'))
    }
    timeout = setTimeout(stop, path === 'status' ? 12000 : 30000)
    if (signal?.aborted) stop()
    else signal?.addEventListener('abort', stop, { once: true })
  })
  try {
    return await Promise.race([exchange(path, job, payload, controller.signal), deadline])
  } finally {
    clearTimeout(timeout)
    signal?.removeEventListener('abort', stop)
  }
}

async function exchange(path, job, payload, signal) {
  const headers = {}
  if (job) headers.Authorization = 'Bearer ' + job
  if (payload) headers['Content-Type'] = 'application/json'
  const response = await fetch(endpoint + '/api/' + path, {
    method: path === 'status' ? 'GET' : 'POST',
    headers,
    body: payload ? JSON.stringify(payload) : undefined,
    mode: 'cors',
    redirect: 'error',
    credentials: 'omit',
    cache: 'no-store',
    referrerPolicy: 'no-referrer',
    signal,
    keepalive: path === 'cancel',
  })
  if (path === 'status') {
    if (response.status === 408 || response.status === 429 || response.status >= 500)
      throw new RetryStatus(response)
    if (response.status === 404 || response.status === 410)
      throw new ServiceError('El turno venció o se canceló. Pulsa Reintentar para volver a la fila.')
  }
  const data = response.ok ? await response.json() : await response.json().catch(() => ({}))
  if (!response.ok || data.state === 'error') {
    throw new ServiceError(
      typeof data.error === 'string' && data.error
        ? data.error.slice(0, 240)
        : 'No se pudo preparar la publicación.',
    )
  }
  return data
}

function waitForStatus(signal, delay) {
  return new Promise((resolve, reject) => {
    // A restored page may have missed several polls while frozen. Resume the
    // same job immediately, without persisting its bearer or resubmitting it.
    const done = () => {
      clearTimeout(timer)
      signal.removeEventListener('abort', done)
      window.removeEventListener('pageshow', restored)
      window.removeEventListener('online', done)
      document.removeEventListener('visibilitychange', visible)
      $('refreshStatus').removeEventListener('click', done)
      $('refreshStatus').disabled = true
      if (signal.aborted) reject(Error('cancel'))
      else resolve()
    }
    const restored = (event) => {
      if (event.persisted) done()
    }
    const visible = () => {
      if (!document.hidden) done()
    }
    const timer = setTimeout(done, delay)
    signal.addEventListener('abort', done, { once: true })
    window.addEventListener('pageshow', restored)
    window.addEventListener('online', done)
    document.addEventListener('visibilitychange', visible)
    $('refreshStatus').addEventListener('click', done)
    $('refreshStatus').disabled = false
    if (signal.aborted) done()
  })
}

function queuePosition({ position, waiting, active, capacity }) {
  const valid =
    Number.isSafeInteger(position) && Number.isSafeInteger(waiting) && position > 0 && position <= waiting
  const next = valid && position === 1
  const title = next ? 'Tu descarga es la siguiente' : 'En espera'
  const label = valid ? 'Posición ' + position + ' de ' + waiting : 'Calculando posición…'
  if ($('queueTitle').textContent !== title) $('queueTitle').textContent = title
  if ($('queuePosition').textContent !== label) $('queuePosition').textContent = label
  const hasCapacity =
    Number.isSafeInteger(capacity) &&
    capacity > 0 &&
    Number.isSafeInteger(active) &&
    active >= 0 &&
    active <= capacity
  const summary = hasCapacity ? active + ' de ' + capacity + ' lugares en uso.' : ''
  if ($('queueCapacity').textContent !== summary) say('queueCapacity', summary)
  $('stage').hidden = $('takingTime').hidden = true
  $('work').classList.remove('showStage')
  $('queue').classList.toggle('next', next)
  $('queue').hidden = false
  $('progress').hidden = true
  say('message', '')
}

function reportProgress(data, format, stage) {
  // Older servers report a coarse 85% while transcoding. Never reuse that
  // figure as a conversion measurement, or infer progress from elapsed time.
  const validPercent = (value) => Number.isFinite(value) && value >= 0 && value <= 100
  const overall = validPercent(data.progress) ? data.progress : null
  const phase = data.phase || (overall >= 85 ? 'preparing' : 'downloading')
  const output = format.toUpperCase()
  const position =
    phase === 'awaiting_conversion' && Number.isSafeInteger(data.encoderPosition) && data.encoderPosition > 0
      ? data.encoderPosition
      : null
  let title,
    info,
    percent = null
  switch (phase) {
    case 'downloading':
      title = overall ? 'Descargando contenido' : 'Buscando la publicación'
      info = 'Mantén abierta esta pestaña mientras recibimos el archivo.'
      if (overall) percent = overall
      break
    case 'merging':
      title = 'Uniendo video y audio'
      info = 'Las pistas llegaron por separado. Estamos combinándolas en un archivo.'
      break
    case 'awaiting_conversion':
      title = 'Esperando para convertir'
      info = position
        ? 'Posición ' +
          position +
          ' en la fila de conversión. ' +
          (position === 1 ? 'Tu video es el siguiente.' : 'Empezará automáticamente cuando sea tu turno.')
        : 'El contenido ya se descargó. La conversión empezará automáticamente cuando haya un lugar libre.'
      break
    case 'converting':
      title = 'Convirtiendo a ' + output
      info =
        format === 'mp4'
          ? 'El video ya se descargó. Si es largo o está en 1080p, convertirlo puede tardar varios minutos.'
          : 'El contenido ya se descargó. La conversión puede tardar unos minutos.'
      if (validPercent(data.conversion)) percent = data.conversion
      break
    case 'finalizing':
      title = 'Finalizando el ' + output
      info = 'Estamos preparando el archivo para que puedas guardarlo.'
      break
    default:
      title = 'Preparando el ' + output
      info = 'Preparar el archivo puede tardar unos minutos. Mantén abierta la pestaña.'
  }

  const key = phase + ':' + percent + ':' + position
  if (stage.key !== key) {
    stage.key = key
    stage.changed = Date.now()
    $('stageTitle').textContent = title
    $('stageInfo').textContent = info
    say('stagePercent', percent === null ? '' : Math.floor(percent) + ' %')
    $('progress').hidden = percent === null
    if (percent === null) $('progress').removeAttribute('value')
    else {
      $('progress').setAttribute(
        'aria-label',
        phase === 'converting' ? 'Progreso de conversión' : 'Progreso de descarga',
      )
      $('progress').value = percent
    }
    $('stage').hidden = false
    $('work').classList.add('showStage')
    say('message', '')
  }
  const slow = Date.now() - stage.changed >= 45000
  const tip =
    phase === 'converting'
      ? 'Si la conversión pasa 90 segundos sin avanzar, se detendrá y podrás reintentar. Actualizar el estado conserva tu descarga.'
      : 'Esta etapa está tardando. Puedes actualizar el estado sin repetir la descarga o cancelar y volver a intentarlo.'
  if ($('takingTime').hidden === slow) say('takingTime', slow ? tip : '')
  $('refreshStatus').hidden = !slow
}

async function prepareRemote(url, task) {
  const payload = jobOptions(url)
  const { signal } = task
  // If a tap cancels before the server issues its id, restore the form immediately
  // and cancel that job as soon as its response arrives.
  const created = request('download', { payload }).then(({ job }) => {
    if (typeof job !== 'string' || !/^[\w-]{1,256}$/.test(job)) throw Error('job')
    return job
  })
  let abortPending
  const stopped = new Promise((resolve) => {
    abortPending = () => resolve(null)
    signal.addEventListener('abort', abortPending, { once: true })
  })
  const job = await Promise.race([created, stopped]).finally(() =>
    signal.removeEventListener('abort', abortPending),
  )
  if (signal.aborted) {
    created.then((key) => request('cancel', { job: key })).catch(() => {})
    throw Error('cancel')
  }
  const cancel = () => request('cancel', { job }).catch(() => {})
  signal.addEventListener('abort', cancel, { once: true })
  let retryDelay = 4000
  const stage = { key: null, changed: 0 }
  try {
    while (!signal.aborted) {
      let data
      try {
        data = await request('status', { job, signal })
      } catch (error) {
        if (signal.aborted || error instanceof ServiceError) throw error
        if (!(
          error instanceof RetryStatus ||
          error instanceof TypeError ||
          error.name === 'AbortError' ||
          error.name === 'NetworkError' ||
          error instanceof SyntaxError
        ))
          throw error
        if ($('retryStatus').hidden) {
          say(
            'retryStatus',
            'Reintentando la conexión… Mantén abierta la pestaña. Tras 3 minutos sin conexión, puedes perder tu turno.',
          )
        }
        $('refreshStatus').hidden = false
        await waitForStatus(signal, Math.max(retryDelay, error.delay || 0))
        retryDelay = Math.min(retryDelay * 2, 30000)
        continue
      }
      if (signal.aborted) throw Error('cancel')
      retryDelay = 4000
      say('retryStatus', '')
      $('refreshStatus').hidden = true
      if (data.state === 'queued') {
        stage.key = null
        queuePosition(data)
        await waitForStatus(signal, 4000)
        continue
      }
      $('queue').hidden = true
      if (data.state === 'ready') {
        if (
          typeof data.file !== 'string' ||
          !/^\/file\/[\w-]{32,}\.(mp3|mp4)$/.test(data.file) ||
          !data.file.endsWith('.' + payload.format)
        )
          throw Error('file')
        const name =
          typeof data.name === 'string' && data.name.endsWith('.' + payload.format)
            ? data.name.replace(/[/\\\u0000-\u001f\u007f]/g, '_')
            : 'QaesDownloader.' + payload.format
        showFile(endpoint + data.file, name, payload.format)
        return
      }
      if (data.state !== 'running') throw Error('status')
      reportProgress(data, payload.format, stage)
      await waitForStatus(signal, 2750)
    }
  } catch (err) {
    if (!signal.aborted && !(err instanceof ServiceError)) cancel()
    throw err
  } finally {
    signal.removeEventListener('abort', cancel)
  }
}

function busy(value) {
  for (const id of ['link', 'clearLink', 'paste', 'mp3', 'mp4', 'quality', 'bookmark']) $(id).disabled = value
  $('mediaForm').classList.toggle('pending', value)
  $('instructions').hidden = value || !$('ready').hidden
  $('queue').hidden = $('stage').hidden = $('takingTime').hidden = $('refreshStatus').hidden = true
  $('work').classList.remove('showStage')
  $('progress').setAttribute('aria-label', 'Progreso de descarga')
  say('retryStatus', '')
  $('submit').hidden = value
  $('progress').removeAttribute('value')
  $('progress').hidden = $('cancel').hidden = !value
  $('openAndroid').hidden = value || !android || !$('ready').hidden || !parseLink($('link').value)
}

async function prepareFile(url) {
  const remote = usesService(url)
  const local = window.publicMedia.kind(url)
  if (!remote && !local) return fallback('Esta publicación no se puede preparar aquí.')
  const task = new AbortController()
  active = task
  busy(true)
  say('message', 'Buscando el archivo…')
  try {
    if (remote) await prepareRemote(url, task)
    else await prepareLocal(url, task, selected, Number($('quality').value))
  } catch (err) {
    const aborted = task.signal.aborted
    task.abort()
    resetDownload()
    $('submitText').textContent = 'Reintentar ' + selected.toUpperCase()
    if (aborted) return say('message', 'Descarga cancelada.')
    if (remote)
      return fallback(
        err instanceof ServiceError ? err.message : 'No se pudo conectar con el servicio de descarga.',
      )
    if (err.name === 'QuotaExceededError')
      return say('message', 'Libera espacio en el celular y vuelve a intentarlo.')
    if (local !== 'file')
      return fallback('El sitio no permite descargar esta publicación desde el navegador.')
    say(
      'message',
      /^No se pudo|^El navegador/.test(err.message)
        ? err.message
        : 'El navegador no pudo preparar el archivo. Puedes abrir el original.',
    )
    $('original').href = url.href
    $('original').hidden = false
  } finally {
    active = null
    busy(false)
  }
}

$('mediaForm').onsubmit = (event) => {
  event.preventDefault()
  if (active) return
  resetDownload()
  const url = parseLink($('link').value)
  if (!url) return say('message', 'Pega un enlace público que empiece por https://')
  $('link').blur()
  prepareFile(url)
}

// The desktop's short-lived secret stays in the fragment of the private URL.
// Never send it to an API, append it to this site's URL, or save it locally.
function pairingTarget(code) {
  try {
    const raw = code.trim()
    if (!/^http:\/\/[\d.]+:\d{1,5}\/#[\w-]{32,128}$/.test(raw)) return null
    const url = new URL(raw)
    if (
      url.href !== raw ||
      !url.port ||
      Number(url.port) < 1024 ||
      !/^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(url.hostname)
    )
      return null
    return url
  } catch {
    return null
  }
}

function connect() {
  const target = pairingTarget($('pairCode').value)
  if (!target) return say('pairStatus', 'Copia el enlace completo del código QR que muestra QaesDownloader.')
  const url = parseLink($('link').value)
  if ($('link').value && !url)
    return say('pairStatus', 'Revisa el enlace de la publicación o borra el campo de arriba.')
  if (url) target.hash += '?' + new URLSearchParams(jobOptions(url))
  $('pairCode').value = ''
  stopScan()
  location.assign(target.href)
}
$('connect').onclick = connect

let scanning = null
function stopScan() {
  scanning = null
  $('camera')
    .srcObject?.getTracks()
    .forEach((track) => track.stop())
  $('camera').srcObject = null
  $('camera').hidden = true
  $('scan').textContent = 'Escanear QR'
}
$('wifiGuide').ontoggle = () => {
  if (!$('wifiGuide').open) {
    stopScan()
    $('pairCode').value = ''
    say('pairStatus', '')
  }
}

$('scan').hidden = !(window.BarcodeDetector && navigator.mediaDevices?.getUserMedia)
$('scan').onclick = async () => {
  if (scanning) return stopScan()
  const scan = {}
  scanning = scan
  $('scan').textContent = 'Cerrar cámara'
  say('pairStatus', '')
  try {
    const detector = new BarcodeDetector({ formats: ['qr_code'] })
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' } },
    })
    if (scanning !== scan) return stream.getTracks().forEach((track) => track.stop())
    const video = $('camera')
    video.srcObject = stream
    video.hidden = false
    await video.play()
    while (scanning === scan && video.srcObject === stream) {
      const codes = await detector.detect(video)
      if (scanning !== scan || video.srcObject !== stream) break
      const code = codes.find((item) => pairingTarget(item.rawValue))
      if (code) {
        $('pairCode').value = code.rawValue
        say('pairStatus', 'Código leído. Pulsa Conectar si es el QR de tu equipo.')
        break
      }
      await new Promise((resolve) => setTimeout(resolve, 250))
    }
  } catch {
    if (scanning === scan)
      say('pairStatus', 'Usa la cámara del celular para copiar el enlace del QR y pégalo en el campo.')
  } finally {
    if (scanning === scan) stopScan()
  }
}

$('androidApp').hidden = $('androidHint').hidden = !android
$('compatibility').textContent = endpoint
  ? 'Prueba con un enlace público de YouTube, TikTok, Instagram, Facebook, X, Reddit o Vimeo. El acceso depende de cada publicación. El servicio de QAES procesa el enlace y conserva el archivo 10 minutos.'
  : 'Para YouTube, TikTok, Instagram y otras redes, usa la app de Android o conecta tu computadora por Wi-Fi.'
document.addEventListener('visibilitychange', () => {
  if (document.hidden) stopScan()
})
window.addEventListener('pagehide', (event) => {
  stopScan()
  $('pairCode').value = ''
  if (!event.persisted) {
    active?.abort()
    resetDownload()
  }
})
render()
setFormat('mp4')
