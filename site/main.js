'use strict'

const byId = (id) => document.getElementById(id)
const platform = navigator.userAgentData?.platform || navigator.platform || ''
const mobile =
  navigator.userAgentData?.mobile ||
  /Android|iPhone|iPod|iPad/i.test(navigator.userAgent) ||
  (/Mac/i.test(platform) && navigator.maxTouchPoints > 1)
const apple = !mobile && /Mac/i.test(platform)
const picker = byId('picker')
const preview = byId('preview')
const notice = byId('notice')
const guide = byId('instalar')

function showGuide(os) {
  const isMac = os === 'mac'
  byId('winGuide').setAttribute('aria-pressed', String(!isMac))
  byId('macGuide').setAttribute('aria-pressed', String(isMac))
  byId('winSteps').hidden = isMac
  byId('macSteps').hidden = !isMac
  notice.hidden = true
}

document.body.classList.toggle('apple', apple)
showGuide(apple ? 'mac' : 'windows')
byId('winGuide').onclick = () => showGuide('windows')
byId('macGuide').onclick = () => showGuide('mac')

byId('mac').onclick = (event) => {
  event.preventDefault()
  picker.showModal()
}
byId('see').onclick = (event) => {
  event.preventDefault()
  preview.showModal()
}
for (const dialog of [picker, preview]) {
  dialog.addEventListener('click', (event) => {
    if (event.target !== dialog) return
    const box = dialog.getBoundingClientRect()
    if (
      event.clientX < box.left ||
      event.clientX > box.right ||
      event.clientY < box.top ||
      event.clientY > box.bottom
    )
      dialog.close()
  })
}

for (const link of document.querySelectorAll('a[data-os]')) {
  link.addEventListener('click', () => {
    if (picker.open) picker.close()
    showGuide(link.dataset.os)
    const file = link.pathname.split('/').pop()
    notice.textContent = 'Cuando termine la descarga, abre ' + file + ' en tu carpeta de Descargas.'
    notice.hidden = false
    guide.scrollIntoView({
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
      block: 'start',
    })
  })
}

if (mobile) {
  document.querySelector('.actions').hidden = true
  document.querySelector('.mobile').hidden = false
  const button = byId('copyLink')
  button.onclick = async () => {
    const url = location.origin + location.pathname
    try {
      await navigator.clipboard.writeText(url)
      button.querySelector('span').textContent = 'Enlace copiado'
      button.querySelector('use').setAttribute('href', '#check')
    } catch {
      const input = byId('address')
      input.value = url
      input.hidden = false
      input.focus()
      input.select()
      button.querySelector('span').textContent = 'Selecciona y copia el enlace'
    }
  }
}
