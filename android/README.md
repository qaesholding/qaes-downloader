# QaesDownloader para Android · Hecho por QAES

Android 10 o posterior, ARM64. El APK funciona en el teléfono sin computadora, cuentas, anuncios ni servicios de conversión. Requiere acceso a Internet y espacio local suficiente.

## Uso

1. Instala el APK firmado de la publicación oficial de QAES.
2. Pega el enlace público de una publicación individual que tengas permiso de guardar.
3. Elige MP4 a 240p, 360p, 480p, 720p o 1080p, o MP3 a 128, 192, 256 o 320 kbps. Toca **Descargar** y deja la app abierta hasta que termine.
4. Toca **Abrir archivo** o busca el resultado en el álbum **QaesDownloader** de tu galería para MP4 o en **Música → QaesDownloader** para MP3. En el gestor de archivos las carpetas son `Movies/QaesDownloader/` y `Music/QaesDownloader/`.

La app conserva la resolución original si es menor que la solicitada. No impone un límite en MB. Necesita espacio para la fuente, el archivo convertido y su copia en la Galería o Música. Las publicaciones protegidas o con acceso restringido y algunos sitios pueden no ser compatibles. Algunos teléfonos con páginas de memoria de 16 KB pueden requerir compatibilidad adicional del fabricante.

La web puede abrir la app mediante `qaesdownloader://prepare?url=...&format=mp4&quality=1080` con un enlace HTTPS público codificado. La app solo rellena el formulario. Revisa la publicación y toca **Descargar** para iniciar la transferencia.

## Privacidad

El texto del portapapeles se lee al tocar **Pegar**. La interfaz local funciona sin acceso web. Un proceso nativo se conecta a la plataforma y a sus proveedores de contenido. Los archivos temporales quedan en la caché privada durante el proceso y se retiran al finalizar. Los archivos completos se publican mediante MediaStore. No se solicitan contactos, cuentas, almacenamiento general ni permisos de seguimiento.

## Construcción

En Linux, instala Python 3.10+, JDK 17 y Android SDK Platform 35 con Build Tools 35.0.0. Define `ANDROID_HOME` y ejecuta `python android/build.py` en la raíz del repositorio. Se verifican las sumas SHA-256 de yt-dlp 2026.12.12 y de los paquetes Maven library y ffmpeg 0.18.1. Se reutilizan el motor de escritorio y las imágenes del proyecto. La carpeta `android/build/` está excluida de Git.

El flujo [Android](../.github/workflows/android.yml) crea un único artefacto ARM64 sin firma para que el responsable de la publicación lo firme con su clave privada. Las actualizaciones deben conservar el identificador y la clave de firma. La compilación separada de prueba usa Android en un emulador x86_64 con una clave temporal. Android Instrumentation valida directamente el motor local, la conversión de un clip sintético a 240p y 192 kbps y la publicación de ambos resultados en Galería y Música mediante MediaStore. La interfaz se comprueba por separado. No se distribuye ese APK de prueba.

## Licencias

Consulta [NOTICES.md](NOTICES.md) y [licenses](licenses/). También se incluyen en la app en **Licencias**.
