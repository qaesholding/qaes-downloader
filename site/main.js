'use strict'

const byId = (id) => document.getElementById(id)
const { ios } = window.qaesInstall
const mobile = window.qaesInstall.mobile && !new URLSearchParams(location.search).has('escritorio')
const platform = navigator.userAgentData?.platform || navigator.platform || ''
const apple = !window.qaesInstall.mobile && /Mac/i.test(platform)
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
  byId('mobileLink').hidden = true
  byId('desktopIntro').hidden = true
  byId('phoneIntro').hidden = false
  if (window.qaesEndpoint)
    byId('phoneIntro').textContent =
      'Descarga publicaciones compatibles en MP4 o MP3 desde el navegador. Instalar la app es opcional.'
  if (/Android/i.test(navigator.userAgent)) {
    byId('androidApp').hidden = false
    byId('phoneIntro').textContent =
      'Pega un enlace de TikTok, YouTube, Instagram y más en la app de Android. Elige MP4 de 240p a 1080p o MP3.'
    byId('androidApp').onclick = () => {
      mobileGuide(false)
      guide.scrollIntoView({ block: 'start' })
    }
  }
  byId('desktopSwitch').hidden = true
  byId('phoneSwitch').hidden = false
  byId('desktopTransfer').hidden = false
  byId('winSteps').hidden = true
  byId('macSteps').hidden = true
  byId('see').href = 'movil.html'
  byId('see').onclick = null
  byId('see').textContent = 'Abrir app'
  function mobileGuide(useIos) {
    byId('iosGuide').setAttribute('aria-pressed', String(useIos))
    byId('androidGuide').setAttribute('aria-pressed', String(!useIos))
    byId('iosSteps').hidden = !useIos
    byId('androidSteps').hidden = useIos
  }
  mobileGuide(ios)
  byId('iosGuide').onclick = () => mobileGuide(true)
  byId('androidGuide').onclick = () => mobileGuide(false)
  const button = byId('copyLink')
  button.onclick = async () => {
    const url = location.origin + '/?escritorio'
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
