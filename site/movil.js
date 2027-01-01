'use strict'

const $ = (id) => document.getElementById(id)
const key = 'qaes.public-links'
const limit = 12
const maxBytes = 80 * 1024 * 1024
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
      const info = document.createElement('div')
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
function resetDownload() {
  if (fileUrl) URL.revokeObjectURL(fileUrl)
  fileUrl = null
  for (const id of ['fileSave', 'original']) {
    $(id).hidden = true
    $(id).removeAttribute('href')
  }
}
function fileType(url) {
  return url?.pathname.match(/\.(mp4|mp3)$/i)?.[1].toLowerCase()
}
function update() {
  resetDownload()
  say('message', '')
  const type = fileType(parseLink($('link').value))
  $('submit').textContent = type ? 'Preparar ' + type.toUpperCase() : 'Guardar enlace'
}
$('link').oninput = update
$('paste').onclick = async () => {
  try {
    const text = await navigator.clipboard.readText()
    $('link').value = text.trim()
    update()
  } catch {
    $('link').focus()
    say('message', 'Mantén pulsado el campo y elige Pegar.')
  }
}
$('cancel').onclick = () => active?.abort()

async function prepareFile(url, type) {
  const task = new AbortController()
  active = task
  $('cancel').hidden = false
  $('submit').disabled = $('link').disabled = $('paste').disabled = true
  const timeout = setTimeout(() => task.abort('timeout'), 90000)
  say('message', 'Preparando archivo…')
  try {
    const response = await fetch(url.href, {
      mode: 'cors',
      credentials: 'omit',
      referrerPolicy: 'no-referrer',
      cache: 'no-store',
      signal: task.signal,
    })
    if (!response.ok || !response.body) throw Error()
    const length = Number(response.headers.get('Content-Length'))
    const mime = type === 'mp4' ? 'video/mp4' : 'audio/mpeg'
    const sent = (response.headers.get('Content-Type') || '').toLowerCase().split(';')[0].trim()
    if (
      !['', 'application/octet-stream', mime, type === 'mp4' ? 'application/mp4' : 'audio/mp3'].includes(sent)
    )
      throw Error()
    if (length > maxBytes) throw new RangeError()
    const reader = response.body.getReader()
    const chunks = []
    let size = 0
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > maxBytes) throw new RangeError()
      chunks.push(value)
      if (length > 0)
        say('message', 'Preparando archivo… ' + Math.min(100, Math.round((size / length) * 100)) + ' %')
    }
    const file = new Blob(chunks, { type: mime })
    const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer())
    const header = String.fromCharCode(...bytes)
    const valid =
      type === 'mp4'
        ? header.slice(4, 8) === 'ftyp'
        : header.startsWith('ID3') || (bytes[0] === 255 && (bytes[1] & 224) === 224)
    if (!valid) throw Error()
    fileUrl = URL.createObjectURL(file)
    $('fileSave').href = fileUrl
    $('fileSave').download = 'QaesDownloader.' + type
    $('fileSave').textContent = 'Guardar ' + type.toUpperCase()
    $('fileSave').hidden = false
    say('message', 'Archivo listo. Si se abre el reproductor, usa Compartir para guardarlo.')
  } catch (error) {
    if (task.signal.aborted && task.signal.reason !== 'timeout') {
      say('message', 'Descarga cancelada.')
      return
    }
    task.abort()
    say(
      'message',
      error instanceof RangeError
        ? 'El archivo supera los 80 MB. Descárgalo en el sitio de origen.'
        : 'No se pudo preparar el archivo. Comprueba el enlace o ábrelo en el sitio de origen.',
    )
    $('original').href = url.href
    $('original').hidden = false
  } finally {
    clearTimeout(timeout)
    active = null
    $('cancel').hidden = true
    $('submit').disabled = $('link').disabled = $('paste').disabled = false
  }
}
$('mediaForm').onsubmit = async (event) => {
  event.preventDefault()
  if (active) return
  resetDownload()
  const url = parseLink($('link').value)
  if (!url) return say('message', 'Pega un enlace público que empiece por https://')
  const type = fileType(url)
  if (type) return prepareFile(url, type)
  if (links.includes(url.href)) return say('message', 'Ya guardaste este enlace.')
  if (links.length >= limit) return say('message', 'Ya tienes 12 enlaces. Quita uno para añadir otro.')
  links.unshift(url.href)
  $('link').value = ''
  persist()
  if (canPersist)
    say('message', 'Enlace guardado. Pásalo a la app de Windows o Mac para descargar la publicación.')
}
render()
update()
