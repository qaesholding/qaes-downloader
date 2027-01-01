'use strict'

;(() => {
  const platform = navigator.userAgentData?.platform || navigator.platform || ''
  const ios =
    /iPhone|iPod|iPad/i.test(navigator.userAgent) || (/Mac/i.test(platform) && navigator.maxTouchPoints > 1)
  const mobile = ios || /Android/i.test(navigator.userAgent) || Boolean(navigator.userAgentData?.mobile)
  const standalone = navigator.standalone || matchMedia('(display-mode: standalone)').matches
  const appPage = location.pathname.endsWith('/movil.html')
  const install = document.getElementById('installMobile')
  const status = document.getElementById('installStatus')
  window.qaesInstall = { mobile, ios }

  const params = new URLSearchParams(location.search)
  if ((mobile || standalone) && !appPage && !params.has('escritorio') && !params.has('instalar')) {
    location.replace('./movil.html')
    return
  }
  if ('serviceWorker' in navigator && (mobile || appPage)) {
    navigator.serviceWorker.register('./sw.js').catch(() => {
      if (appPage) {
        status.hidden = false
        status.textContent = 'En este navegador necesitas conexión para volver a abrir la app.'
      }
    })
  }

  const help = document.createElement('dialog')
  help.id = 'mobileHelp'
  help.setAttribute('aria-labelledby', 'helpTitle')
  help.innerHTML = `
    <form method="dialog">
      <button class="close" aria-label="Cerrar">
        <svg viewBox="0 0 24 24" class="line" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
      </button>
    </form>
    <img src="brand.svg" width="48" height="48" alt="">
    <h2 id="helpTitle">Instala en tu celular</h2>
    <div id="qrPanel" hidden>
      <p>Escanea el código con la cámara de tu celular y abre el enlace.</p>
      <img src="mobile-qr.svg" width="184" height="184" alt="Código QR de la página de instalación">
      <p>La versión web se abrirá directamente. Para agregarla a tu pantalla de inicio, toca <b>Instalar</b>.</p>
    </div>
    <ol id="helpIos" hidden>
      <li>Abre esta página en <b>Safari</b>.</li>
      <li>Toca <svg class="line" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 9H5v12h14V9h-3M12 14V2M8 6l4-4 4 4"/></svg><b>Compartir</b> y elige <b>Agregar a Inicio</b>.</li>
      <li>Activa <b>Abrir como app web</b> si aparece y toca <b>Agregar</b>.</li>
    </ol>
    <ol id="helpAndroid" hidden>
      <li>Abre esta página en <b>Chrome</b>.</li>
      <li>Toca el menú <b>⋮</b> y busca <b>Instalar</b> o <b>Agregar a pantalla principal</b>.</li>
      <li>Confirma y abre el icono morado de <b>QaesDownloader</b>.</li>
    </ol>
    <button type="button" id="nativePrompt" class="cta" hidden>Instalar ahora</button>
    <a href="./movil.html" id="tryMobile">Usar la versión web</a>
  `
  document.body.appendChild(help)
  const qr = help.querySelector('#qrPanel')
  const promptButton = help.querySelector('#nativePrompt')
  const tryMobile = help.querySelector('#tryMobile')
  qr.hidden = mobile
  help.querySelector('#helpIos').hidden = !ios
  help.querySelector('#helpAndroid').hidden = !mobile || ios
  if (mobile) help.querySelector('h2').textContent = ios ? 'Instalar con Safari' : 'Instalar con Chrome'
  if (appPage) {
    tryMobile.textContent = 'Seguir en el navegador'
    tryMobile.onclick = (event) => {
      event.preventDefault()
      help.close()
    }
  }
  const link = document.getElementById('mobileLink')
  if (link) link.onclick = () => help.showModal()
  help.onclick = (event) => {
    if (event.target !== help) return
    const rect = help.getBoundingClientRect()
    if (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    )
      help.close()
  }

  if (standalone) {
    install.hidden = true
    return
  }
  let deferred = null
  let installed = false

  function complete() {
    if (help.open) help.close()
    installed = true
    deferred = null
    install.hidden = true
    document.getElementById('mobileQuestion')?.setAttribute('hidden', '')
    status.hidden = false
    status.textContent = 'Instalación aceptada. Busca el icono de QaesDownloader en tu pantalla de inicio.'
  }

  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault()
    if (installed || (!mobile && !appPage)) return
    deferred = event
    promptButton.hidden = false
  })
  window.addEventListener('appinstalled', complete)

  async function requestInstall() {
    if (installed || install.disabled) return
    install.disabled = true
    try {
      if (deferred) {
        const event = deferred
        deferred = null
        promptButton.hidden = true
        if (help.open) help.close()
        const response = await event.prompt()
        const choice = response || (await event.userChoice)
        if (choice?.outcome === 'accepted') complete()
        return
      }
      if (!ios && typeof navigator.install === 'function') {
        await navigator.install()
        complete()
        return
      }
    } catch (error) {
      if (error.name === 'AbortError') return
    } finally {
      install.disabled = false
    }
    if (!help.open && !installed) help.showModal()
  }
  install.onclick = requestInstall
  promptButton.onclick = requestInstall
})()
