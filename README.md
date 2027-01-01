# QaesDownloader

**Hecho por QAES** · 0 anuncios · Todo gratis · Código abierto.

Guarda publicaciones públicas como video MP4 o audio MP3. Elige la calidad desde tu celular o computadora. En Windows y Mac puedes preparar hasta 12 enlaces a la vez.

## Descargar e instalar

**[Descarga gratis desde la página de QAES](https://qaes-downloader.vercel.app/)**. La página muestra la opción para tu equipo y los pasos de instalación.

| Tu equipo | Instalador | Cómo instalar |
| --- | --- | --- |
| Android 10 o posterior, ARM64 | [Descargar APK para Android](https://github.com/qaesholding/qaes-downloader/releases/latest/download/QaesDownloader-Android.apk) | Abre el archivo oficial y confirma la instalación. |
| Windows 10 u 11 de 64 bits | [Descargar para Windows](https://github.com/qaesholding/qaes-downloader/releases/latest/download/QaesDownloader-Windows-x64.exe) | Abre el archivo y pulsa **Instalar**. La aplicación se abrirá al terminar. |
| Mac con chip de Apple (M1, M2, M3 o posterior) | [Descargar para Mac con chip de Apple](https://github.com/qaesholding/qaes-downloader/releases/latest/download/QaesDownloader-Mac-arm64.dmg) | Abre el archivo y arrastra QaesDownloader a **Aplicaciones**. |
| Mac con procesador Intel | [Descargar para Mac Intel](https://github.com/qaesholding/qaes-downloader/releases/latest/download/QaesDownloader-Mac-x64.dmg) | Abre el archivo y arrastra QaesDownloader a **Aplicaciones**. |

En macOS 13 o posterior, el menú Apple → **Acerca de esta Mac** indica si tienes un chip de Apple o un procesador Intel. Abre la app desde **Aplicaciones**.

Los paquetes de escritorio incluyen el motor de descarga, FFmpeg y Deno. Windows puede instalar WebView2 de Microsoft si hace falta. El instalador de Windows no tiene firma comercial y la app de Mac usa una firma local sin notarización de Apple. El sistema puede mostrar una advertencia o bloquear la apertura. Comprueba que descargaste el archivo de [las versiones oficiales de QAES](https://github.com/qaesholding/qaes-downloader/releases). [Ayuda de Apple](https://support.apple.com/es-mx/guide/mac-help/mh40616/mac).

![Pantalla de QaesDownloader](site/preview.png)

## Descargar desde el celular

### En Safari o Chrome, sin instalar

1. Abre [QaesDownloader en tu celular](https://qaes-downloader.vercel.app/movil.html), pega el enlace de una publicación y elige MP4 o MP3 y la calidad.
2. Pulsa **Descargar**. Para un MP4 en iPhone o iPad, toca **Guardar en Fotos** y elige **Guardar video** en el menú Compartir. Safari puede pedirte un segundo toque para abrir el menú. Si el navegador no admite compartir ese archivo, usa **Descargar archivo**. Los MP3 se guardan como archivos de audio.
3. También puedes guardar hasta 12 enlaces en este navegador. **Guardar enlace** conserva la dirección en tu dispositivo y no inicia la descarga.

Los archivos directos y las publicaciones públicas de Bluesky, Mastodon y PeerTube se procesan localmente cuando su servidor admite la conexión. Para un archivo compatible sin conversión, selecciona **Original**. Al convertir se carga [FFmpeg.wasm](https://github.com/ffmpegwasm/ffmpeg.wasm) desde jsDelivr o unpkg y se comprueba la integridad de la versión 0.12.10 de @ffmpeg/core. Necesitas espacio y memoria suficientes.

El servidor prepara **hasta cinco descargas simultáneas**. A partir de la sexta verás tu posición en la fila, que admite hasta 16 en espera. Cuando llegue tu turno, la descarga empezará automáticamente. Mantén abierta la pestaña. Si mientras esperas el navegador deja de consultar el estado durante tres minutos, se libera tu lugar. Puedes cancelar en cualquier momento.

Si hay que volver a codificar el video para que tu celular pueda reproducirlo, verás el progreso de esa etapa por separado. Pueden convertirse dos videos de este tipo al mismo tiempo. Los demás archivos pueden seguir descargándose. Si se interrumpe la conexión, puedes actualizar el estado sin enviar otra solicitud.

Cuando aparece el aviso del servidor de QAES, **Descargar** envía el enlace, formato y calidad al [servicio de conversión](cloud/README.md). Solo procesa publicaciones individuales de las redes admitidas, entre ellas YouTube, TikTok, Instagram, Facebook, X, Reddit y Vimeo. No compartas el enlace temporal al resultado. Dura 10 minutos y cualquiera que lo tenga puede obtener el archivo. Los límites de uso del servidor y las restricciones de cada plataforma pueden impedir la descarga. La aplicación para Android y el modo Wi-Fi funcionan independientemente del servidor.

### Android sin computadora

Abre el APK oficial, pulsa **Pegar** y elige MP4 en 240p, 360p, 480p, 720p o 1080p, o MP3 en 128, 192, 256 o 320 kbps. Toca **Descargar** y deja la app abierta. Los MP4 quedan en el álbum **QaesDownloader** de la galería y los MP3 en **Música → QaesDownloader**. [Más información sobre Android y sus licencias](android/README.md).

El APK está firmado con la clave de QAES. La huella SHA-256 del certificado es `b67d409a762cba30af8829d8a21d131c81027f03a68dbd6366c0ac2d3f0615bf`.

### iPhone, iPad o Android por Wi-Fi

Con la versión 1.2 de Windows o Mac puedes usar el motor de escritorio desde el navegador del teléfono.

1. Conecta el celular y la computadora a la misma red Wi-Fi privada de confianza.
2. En la app de escritorio pulsa **Celular** y **Mostrar código QR**. Mantén esa ventana abierta.
3. Escanea el código con la cámara del teléfono. Abre el enlace, pega la URL de una publicación pública, elige MP4 o MP3 y selecciona la calidad.
4. Guarda el archivo en el celular. Cuando termine la transferencia, pulsa **Desconectar** en la computadora.

El servidor solo se activa si lo solicitas. Usa una dirección local, un código temporal y HTTP sin cifrado. No lo actives en redes públicas ni compartas el código. Cerrar la ventana de emparejamiento cancela la sesión y retira los archivos temporales. Se admite un trabajo a la vez. No hay un tope fijo de tamaño. Se necesita espacio en ambos equipos.

## Tu primera descarga en Windows o Mac

1. Copia el enlace de una publicación que tengas permiso de guardar.
2. Pulsa **Pegar** y selecciona **MP4** para video o **MP3** para audio.
3. Elige la calidad y pulsa **Analizar**. Revisa el resultado y pulsa **Descargar**.

En MP4 puedes elegir 240p, 360p, 480p, 720p, 1080p o máxima calidad. Si el original tiene menos resolución, se conserva la disponible. En MP3 puedes elegir 128, 192, 256 o 320 kbps. Todas las opciones son gratuitas.

La compatibilidad depende de [los sitios admitidos por yt-dlp](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) y de las condiciones de cada publicación. No todas las publicaciones se pueden descargar. La app procesa los enlaces en tu equipo y guarda el historial en tu perfil local.

## Donar a QAES

[Haz una donación de monto libre con Mercado Pago](https://link.mercadopago.com.mx/casaqaesmx) si quieres apoyar el proyecto. Todas las funciones son gratuitas.

## Desarrollo

Usa Python 3.14 en un entorno virtual e instala las dependencias con `python -m pip install -r requirements.txt`. Ejecuta `python app.py`. Para ejecutar desde el código fuente, instala FFmpeg con ffprobe y Deno en el PATH o colócalos en `build/tools/`.

- **Pruebas**. Instala `imageio-ffmpeg==0.8.2` y ejecuta `python -m unittest -v tests.test_media tests.test_phone` y `python -m tests.window`. Se usa un clip sintético local.
- **Instaladores**. Primero ejecuta el flujo [FFmpeg](.github/workflows/codecs.yml) en GitHub Actions. Luego indica su identificador de ejecución en el flujo [Desktop](.github/workflows/desktop.yml). Se crea y prueba cada instalador en su sistema. Los scripts locales son `build-windows.ps1` (Inno Setup 6) y `build_app.py` (macOS con dmgbuild). Consulta las versiones de las herramientas en el flujo.
- **Licencias**. El código de QaesDownloader usa la [licencia MIT](LICENSE). Las dependencias conservan sus propias licencias. Cada paquete incluye una carpeta Licencias. El [código fuente de FFmpeg y sus bibliotecas](https://github.com/qaesholding/qaes-downloader/releases/download/v1.2.0/FFmpeg-sources.zip) incluye la receta de compilación de esta versión.

## Página de descarga

La carpeta [site](site/) contiene la web estática publicada en Vercel. Para verla en local, ejecuta `python -m http.server 8080 --bind 127.0.0.1 --directory site` y abre [localhost](http://127.0.0.1:8080/). Los botones apuntan a los instaladores públicos de GitHub Releases.

## English quick start

Choose the installer for your computer in the table above. On Windows, open it and select **Instalar**. On Mac, open the disk image and drag QaesDownloader to **Applications**. Paste an authorized public link, choose MP4 or MP3 and your preferred quality, select **Analizar**, then **Descargar**.
