'use strict'

const $ = (id) => document.getElementById(id)
const drafts = []
const queue = []
const defaults = { mp4: 1080, mp3: 192 }
let api, qualities, toastTimer
let batchFormat = 'mp4'
let analyzing = 0
let active = null

function message(text = '') {
  $('alert').textContent = text
  $('alert').hidden = !text
}

function toast(text) {
  clearTimeout(toastTimer)
  $('toast').textContent = text
  $('toast').hidden = false
  toastTimer = setTimeout(() => {
    $('toast').hidden = true
  }, 4000)
}

function theme(dark) {
  document.documentElement.classList.toggle('dark', dark)
  $('theme')
    .querySelector('use')
    .setAttribute('href', dark ? '#sun' : '#moon')
  const label = dark ? 'Activar modo claro' : 'Activar modo oscuro'
  $('theme').title = label
  $('theme').setAttribute('aria-label', label)
}

function connection() {
  $('status').classList.toggle('off', !navigator.onLine)
  $('status').lastElementChild.textContent = navigator.onLine ? 'Conectado' : 'Sin conexión'
}

function duration(seconds) {
  if (!seconds) return ''
  const total = Math.floor(seconds)
  const hours = Math.floor(total / 3600)
  const pad = (n) => String(n).padStart(2, '0')
  return (hours ? hours + ':' : '') + pad(Math.floor(total / 60) % 60) + ':' + pad(total % 60)
}

function fillQuality(select, format, value) {
  const audio = format === 'mp3'
  const options = qualities[format].map((number) => {
    const label = audio ? number + ' kbps' : number + 'p'
    return new Option(label, String(number))
  })
  if (!audio) options.push(new Option('Máxima', 'best'))
  select.replaceChildren(...options)
  select.value = String(value)
}

function batchOptions(format) {
  batchFormat = format
  $('kind').textContent = format === 'mp4' ? 'videos' : 'audio'
  for (const id of ['mp4', 'mp3']) {
    $(id).setAttribute('aria-pressed', String(id === format))
  }
  fillQuality($('quality'), format, defaults[format])
  for (const draft of drafts) {
    if (draft === active || queue.includes(draft)) continue
    draft.format.value = format
    fillQuality(draft.quality, format, defaults[format])
    renderDraft(draft)
  }
}

function changed() {
  $('url').rows = Math.min(4, $('url').value.split('\n').length)
  $('resetBtn').hidden = !$('url').value
  $('pasteBtn').hidden = !!$('url').value
  message()
}

const linkStart = /^(?:https?:\/\/|(?:[\w-]+\.)+[\w-]+\/)/i

function addLinks(text) {
  if (!api) return
  const links = [
    ...new Set(
      text
        .trim()
        .split(/\s+/)
        .filter((token) => linkStart.test(token)),
    ),
  ]
  if (!links.length) {
    $('url').focus()
    message('Pega el enlace de una publicación pública.')
    return
  }
  const fresh = links.filter((url) => !drafts.some((draft) => draft.url === url))
  const limit = 12 - drafts.length
  const remaining = fresh.slice(limit)
  $('url').value = remaining.join('\n')
  changed()
  if (remaining.length)
    message('Puedes preparar hasta 12 enlaces a la vez. Los demás siguen en el cuadro de texto.')
  else if (!fresh.length) toast('Esos enlaces ya están en la lista.')
  for (const url of fresh.slice(0, limit)) {
    const row = $('draft').content.firstElementChild.cloneNode(true)
    const find = (selector) => row.querySelector(selector)
    const draft = {
      url,
      row,
      stage: 'waiting',
      image: find('img'),
      title: find('h3'),
      tag: find('.tag'),
      detail: find('p'),
      bar: find('progress'),
      format: find('.format'),
      quality: find('.resolution'),
      save: find('.save'),
      alternate: find('.alternate'),
      remove: find('.remove'),
    }
    draft.format.value = batchFormat
    fillQuality(draft.quality, batchFormat, defaults[batchFormat])
    draft.format.onchange = () => {
      const format = draft.format.value
      fillQuality(draft.quality, format, defaults[format])
      renderDraft(draft)
    }
    draft.quality.onchange = () => renderDraft(draft)
    draft.image.onerror = () => {
      draft.image.hidden = true
    }
    draft.save.onclick = () => enqueue([draft])
    draft.remove.onclick = () => removeDraft(draft)
    draft.alternate.onclick = () => {
      if (draft === active) return cancelTask(draft)
      if (draft.stage === 'error') {
        draft.stage = 'waiting'
        draft.info = null
        draft.image.hidden = true
        renderDraft(draft)
        analyzeNext()
      } else {
        dequeue(draft)
        renderDraft(draft)
        runNext()
      }
    }
    drafts.push(draft)
    $('drafts').append(row)
    renderDraft(draft)
  }
  analyzeNext()
}

function eligible(draft) {
  if (queue.includes(draft)) return false
  if (draft.stage === 'ready') return !draft.save.disabled
  return ['waiting', 'loading'].includes(draft.stage)
}

function refreshBatch() {
  const count = drafts.length
  $('preview').hidden = !count
  $('previewCount').textContent = count === 1 ? '1 enlace' : count + ' enlaces'
  $('saveAll').hidden = count < 2 || !drafts.some(eligible)
  $('chooseBtn').disabled = !!active || queue.length > 0
}

function renderDraft(draft) {
  const { stage, info } = draft
  const queued = queue.includes(draft)
  const busy = stage === 'running'
  draft.row.classList.toggle('loading', stage === 'loading')
  draft.row.classList.toggle('error', stage === 'error')
  draft.title.textContent = info?.title || draft.url
  draft.title.title = draft.url
  draft.tag.textContent = info?.platform || 'Enlace'
  draft.format.hidden = draft.quality.hidden = stage !== 'ready'
  draft.format.disabled = draft.quality.disabled = queued
  draft.save.hidden = stage !== 'ready' || queued
  draft.remove.hidden = busy
  draft.remove.setAttribute('aria-label', 'Quitar ' + draft.title.textContent)
  draft.bar.hidden = !busy
  draft.alternate.hidden = !(stage === 'error' || queued || busy)
  draft.alternate.disabled = !!draft.cancel
  draft.alternate.textContent = stage === 'error' ? 'Reintentar' : queued ? 'Quitar de la cola' : 'Cancelar'
  draft.save.parentElement.hidden = draft.save.hidden && draft.alternate.hidden
  if (stage === 'waiting') draft.detail.textContent = 'Esperando para analizar…'
  if (stage === 'loading') draft.detail.textContent = 'Analizando enlace…'
  if (stage === 'error') draft.detail.textContent = draft.error
  if (stage === 'ready') {
    const audio = draft.format.value === 'mp3'
    const limit = info.maxResolution && info.maxResolution < Number(draft.quality.value)
    const source = !audio && limit ? 'Original de ' + info.maxResolution + 'p' : ''
    const unavailable = audio ? !info.audio : !info.video
    draft.save.disabled = unavailable
    if (unavailable) {
      draft.detail.textContent = audio
        ? 'Esta publicación no tiene audio.'
        : 'Esta publicación solo tiene audio.'
    } else {
      draft.detail.textContent = queued
        ? 'En cola'
        : [info.author, duration(info.duration), source].filter(Boolean).join(' · ')
    }
    draft.detail.hidden = !draft.detail.textContent
  } else draft.detail.hidden = false
  if (busy) {
    const kind = draft.format.value.toUpperCase()
    if (draft.cancel) draft.detail.textContent = 'Cancelando…'
    else if (draft.percent >= 85) draft.detail.textContent = 'Preparando ' + kind + '…'
    else
      draft.detail.textContent = draft.percent
        ? 'Descargando · ' + draft.percent + ' %'
        : 'Iniciando descarga…'
    if (draft.percent && draft.percent < 85) draft.bar.value = draft.percent
    else draft.bar.removeAttribute('value')
  }
  refreshBatch()
}

function dequeue(draft) {
  const index = queue.indexOf(draft)
  if (index !== -1) queue.splice(index, 1)
}

function removeDraft(draft) {
  dequeue(draft)
  drafts.splice(drafts.indexOf(draft), 1)
  draft.row.remove()
  refreshBatch()
  runNext()
}

function failDraft(draft, error) {
  dequeue(draft)
  draft.cancel = false
  draft.stage = 'error'
  draft.error = error.message || 'No se pudo procesar el enlace.'
  renderDraft(draft)
}

function analyzeNext() {
  while (analyzing < 2) {
    const draft = drafts.find((item) => item.stage === 'waiting')
    if (!draft) break
    analyzing++
    draft.stage = 'loading'
    renderDraft(draft)
    analyzeLink(draft)
  }
}

async function analyzeLink(draft) {
  try {
    const info = await api.analyze(draft.url)
    if (!drafts.includes(draft)) return
    draft.info = info
    draft.stage = 'ready'
    draft.format.setAttribute('aria-label', 'Formato de ' + info.title)
    draft.quality.setAttribute('aria-label', 'Calidad de ' + info.title)
    draft.image.hidden = !info.thumbnail
    if (info.thumbnail) draft.image.src = info.thumbnail
    renderDraft(draft)
    if (draft.save.disabled) {
      dequeue(draft)
      renderDraft(draft)
    }
  } catch (err) {
    if (drafts.includes(draft)) failDraft(draft, err)
  } finally {
    analyzing--
    analyzeNext()
    runNext()
  }
}

function enqueue(items) {
  for (const draft of items.filter(eligible)) {
    queue.push(draft)
    renderDraft(draft)
  }
  runNext()
}

async function runNext() {
  if (active || queue[0]?.stage !== 'ready') return
  const draft = queue.shift()
  active = draft
  draft.stage = 'running'
  draft.percent = 0
  draft.cancel = false
  renderDraft(draft)
  const timer = setInterval(async () => {
    const percent = await api.progress()
    if (active === draft) {
      draft.percent = percent
      renderDraft(draft)
    }
  }, 500)
  try {
    const quality = draft.quality.value === 'best' ? null : Number(draft.quality.value)
    const result = await api.download(draft.url, draft.info.title, draft.format.value, quality)
    if (result.cancelled) {
      draft.stage = 'ready'
      draft.cancel = false
      renderDraft(draft)
      toast('Descarga cancelada.')
    } else {
      removeDraft(draft)
      toast(result.warning || draft.format.value.toUpperCase() + ' guardado en tu carpeta.')
      await refreshHistory().catch(() => toast('Archivo guardado. No se pudo actualizar el historial.'))
    }
  } catch (err) {
    failDraft(draft, err)
  } finally {
    clearInterval(timer)
    active = null
    refreshBatch()
    runNext()
  }
}

async function cancelTask(draft) {
  draft.cancel = true
  renderDraft(draft)
  await api.cancel()
}

function element(tag, cls, text = '') {
  const el = document.createElement(tag)
  el.className = cls
  el.textContent = text
  return el
}

function record(row) {
  const article = element('article', 'row')
  const box = element('div', 'thumb')
  box.innerHTML = row.format === 'MP3' ? '<svg><use href="#music"/></svg>' : '<svg><use href="#file"/></svg>'
  const info = element('div', 'info')
  const title = element('h3', '', row.title)
  title.title = row.name
  const date = new Date(row.date.replace(' ', 'T')).toLocaleString('es-MX', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
  const meta = row.size
    ? (row.size / 1048576).toFixed(1) + ' MB · ' + date
    : 'El archivo se movió o se eliminó.'
  info.append(element('div', 'tag', row.format), title, element('p', '', meta))
  article.append(box, info)
  if (row.size) {
    const play = element('button', 'outline')
    play.setAttribute('aria-label', 'Reproducir ' + row.title)
    play.innerHTML = '<svg><use href="#play"/></svg><span>Reproducir</span>'
    play.onclick = () => api.play(row.id).catch((err) => toast(err.message))
    article.append(play)
  }
  return article
}

function folder(path) {
  $('folderPath').textContent = path
  $('folderBtn').title = path
}

function historyList(state) {
  folder(state.folder)
  $('empty').hidden = !!state.history.length
  $('clearBtn').hidden = !state.history.length
  $('records').replaceChildren(...state.history.map(record))
}

async function refreshHistory() {
  historyList(await api.state())
}

async function start() {
  const state = await window.pywebview.api.state()
  api = window.pywebview.api
  qualities = state.qualities
  $('version').textContent = 'QaesDownloader ' + state.version + ' · QAES'
  theme(state.theme === 'dark')
  historyList(state)
  batchOptions(batchFormat)
  connection()
  window.addEventListener('online', connection)
  window.addEventListener('offline', connection)
  $('theme').onclick = () => {
    const dark = !document.documentElement.classList.contains('dark')
    theme(dark)
    api.theme(dark ? 'dark' : 'light')
  }
  $('mp4').onclick = () => batchOptions('mp4')
  $('mp3').onclick = () => batchOptions('mp3')
  $('quality').onchange = () => {
    defaults[batchFormat] = $('quality').value
    batchOptions(batchFormat)
  }
  $('url').oninput = changed
  $('resetBtn').onclick = () => {
    $('url').value = ''
    changed()
    $('url').focus()
  }
  $('form').onsubmit = (event) => {
    event.preventDefault()
    addLinks($('url').value)
  }
  $('url').onkeydown = (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      addLinks($('url').value)
    }
  }
  document.addEventListener('paste', (event) => {
    if (document.querySelector('dialog[open]')) return
    const text = event.clipboardData?.getData('text/plain')
    if (!text || !text.split(/\s+/).some((token) => linkStart.test(token))) return
    event.preventDefault()
    const input = $('url')
    input.setRangeText(text, input.selectionStart, input.selectionEnd, 'end')
    addLinks(input.value)
  })
  $('pasteBtn').onclick = async () => {
    try {
      const text = await api.paste()
      $('url').focus()
      addLinks(text)
    } catch {
      toast('Pega los enlaces con el teclado.')
    }
  }
  $('saveAll').onclick = () => enqueue(drafts)
  $('folderBtn').onclick = () => api.open_folder().catch((err) => toast(err.message))
  $('chooseBtn').onclick = () =>
    api
      .choose_folder()
      .then(folder)
      .catch((err) => toast(err.message))
  const phone = $('phoneDialog')
  let pairing = false
  $('phoneBtn').onclick = () => {
    if (pairing) return
    $('phoneWelcome').hidden = false
    $('phonePair').hidden = true
    $('phoneError').hidden = true
    phone.showModal()
  }
  $('phoneStart').onclick = async () => {
    if (pairing) return
    pairing = true
    $('phoneStart').disabled = true
    $('phoneError').hidden = true
    try {
      const session = await api.start_phone()
      if (!phone.open) {
        await api.stop_phone()
        return
      }
      $('phoneQr').src = session.qr
      $('phoneWelcome').hidden = true
      $('phonePair').hidden = false
    } catch (error) {
      $('phoneError').textContent = error.message || 'No se pudo activar la conexión.'
      $('phoneError').hidden = false
    } finally {
      pairing = false
      $('phoneStart').disabled = false
    }
  }
  async function disconnectPhone() {
    $('phoneQr').removeAttribute('src')
    if (!pairing && !$('phonePair').hidden) {
      $('phonePair').hidden = true
      $('phoneBtn').disabled = true
      try {
        await api.stop_phone()
      } finally {
        $('phoneBtn').disabled = false
      }
    }
  }
  phone.oncancel = disconnectPhone
  phone.onclose = () => {
    if (!phone.open) disconnectPhone()
  }
  $('helpBtn').onclick = () => $('helpDialog').showModal()
  $('credit').onclick = () => api.project()
  document.querySelectorAll('.dismiss').forEach((btn) => {
    btn.onclick = () => {
      const current = btn.closest('dialog')
      if (current === phone) disconnectPhone()
      current.close()
    }
  })
  $('clearBtn').onclick = () => $('confirmDialog').showModal()
  $('confirmBtn').onclick = async () => {
    $('confirmDialog').close()
    try {
      await api.clear()
      await refreshHistory()
      toast('Historial vacío.')
    } catch {
      toast('No se pudo limpiar el historial.')
    }
  }
  changed()
}

for (const event of ['dragover', 'drop']) {
  document.addEventListener(event, (e) => e.preventDefault())
}
window.addEventListener(
  'pywebviewready',
  () => {
    start().catch(() => message('No se pudo abrir la biblioteca. Cierra la app y vuelve a intentarlo.'))
  },
  { once: true },
)
