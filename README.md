# QaesDownloader

QaesDownloader guarda videos públicos como MP4 desde una ventana de Windows. Puedes analizar hasta 12 enlaces por lote, elegir la calidad de cada video y guardar uno o todos en la carpeta que elijas.

## Descargar para Windows

1. Descarga **QaesDownloader-1.0.0-Windows-x64.zip** desde [Releases](https://github.com/qaesholding/qaes-downloader/releases/latest).
2. Extrae el ZIP completo y abre **QaesDownloader.exe** dentro de la carpeta.
3. Pega los enlaces, haz clic en **Analizar enlaces** y elige **Descargar MP4** o **Descargar todos**.

El paquete incluye Python y el motor yt-dlp. La ventana muestra la carpeta de destino y permite cambiarla. El historial queda en tu perfil de Windows. Para una descarga, usa el enlace de una sola publicación que tengas permiso de guardar.

## Sitios y formatos

Puedes usar enlaces de TikTok, Instagram, Facebook, YouTube, X y otros sitios que reconoce yt-dlp. Las opciones de calidad dependen del MP4 disponible para cada publicación. [Lista de sitios compatibles](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md)

- **FFmpeg** permite combinar pistas de video MP4 y audio M4A cuando la plataforma las entrega por separado. Instálalo con `winget install --id Gyan.FFmpeg -e` y vuelve a abrir la app. [FFmpeg](https://ffmpeg.org/download.html)
- **Deno** permite a yt-dlp procesar los videos de YouTube que requieren JavaScript. Instálalo con `winget install --id DenoLand.Deno -e` y vuelve a abrir la app. También se detecta Node.js. [Requisitos de YouTube en yt-dlp](https://github.com/yt-dlp/yt-dlp/wiki/ejs)

## Ejecutar y compilar

Usa Windows x64 con Python 3.14 x64 y Tcl/Tk. Ejecuta estos comandos desde la raíz del repositorio en PowerShell.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Para generar el paquete portable, ejecuta `.\build-windows.ps1`. El ZIP se crea en `dist/`.

El código de QaesDownloader se publica bajo la [licencia MIT](LICENSE). El ZIP incluye los avisos de las dependencias redistribuidas y enlaces a sus fuentes.

## English quick start

Download the Windows x64 ZIP from [Releases](https://github.com/qaesholding/qaes-downloader/releases/latest), extract the whole archive, and run **QaesDownloader.exe**. Paste public video links, choose **Analizar enlaces** (Analyze links), then **Descargar MP4** (Download MP4) or **Descargar todos** (Download all). FFmpeg combines separate video and audio tracks. Deno enables YouTube videos that require a JavaScript runtime.
