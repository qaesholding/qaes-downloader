'use strict'

// Pinned @ffmpeg/core 0.12.10 (single-threaded). Both files must match the npm release.
// FFmpeg runs inside this worker. Media files are never sent to a conversion service.
const hashes = {
  js: 'sha384-sKfkiFtvUk+vexk+0EUhEh366190/4WpgUAsUvaxEfyg7+E1Zt5Y5hrsU808g8Q9',
  wasm: 'sha384-U1VDhkPYrM3wTCT4/vjSpSsKqG/UjljYrYCI4hBSJ02svbCkxuCi6U6u/peg5vpW',
}

async function resource(type) {
  const path = '@ffmpeg/core@0.12.10/dist/umd/ffmpeg-core.' + type
  for (const prefix of ['https://cdn.jsdelivr.net/npm/', 'https://unpkg.com/']) {
    try {
      const response = await fetch(prefix + path, {
        integrity: hashes[type],
        credentials: 'omit',
        referrerPolicy: 'no-referrer',
      })
      if (response.ok) return await response.arrayBuffer()
    } catch {
      // The second mirror is pinned to exactly the same release.
    }
  }
  throw Error('engine')
}

async function engine() {
  const [script, wasmBinary] = await Promise.all([resource('js'), resource('wasm')])
  const uri = URL.createObjectURL(new Blob([script], { type: 'text/javascript' }))
  try {
    importScripts(uri)
  } finally {
    URL.revokeObjectURL(uri)
  }
  return self.createFFmpegCore({ wasmBinary })
}

self.onmessage = async ({ data }) => {
  const { file, format, quality } = data
  try {
    const core = await engine()
    const fs = core.FS
    fs.mkdir('/media')
    fs.mount(fs.filesystems.WORKERFS, { blobs: [{ name: 'source', data: file }] }, '/media')
    const output = 'result.' + format
    let last = -1
    core.setProgress(({ progress }) => {
      const n = Math.trunc(progress * 100)
      if (n >= 0 && n <= 100 && n > last) {
        postMessage({ percent: n })
        last = n
      }
    })
    const args = [
      '-v',
      'error',
      '-protocol_whitelist',
      'file',
      '-format_whitelist',
      'mov,mp3,aac,matroska,webm,ogg,wav,flac',
      '-i',
      '/media/source',
      '-map_metadata',
      '-1',
      '-map_chapters',
      '-1',
      '-threads',
      '1',
    ]
    if (format === 'mp3') {
      args.push(
        '-map',
        '0:a:0',
        '-vn',
        '-c:a',
        'libmp3lame',
        '-ar',
        '44100',
        '-ac',
        '2',
        '-b:a',
        quality + 'k',
      )
    } else {
      const edge = 'trunc(min(min(iw,ih),' + quality + ')/2)*2'
      args.push(
        '-map',
        '0:V:0',
        '-map',
        '0:a:0?',
        '-vf',
        "scale='if(gt(iw,ih),-2," + edge + ")':'if(gt(iw,ih)," + edge + ",-2)'",
        '-c:v',
        'libx264',
        '-preset',
        'ultrafast',
        '-crf',
        '22',
        '-pix_fmt',
        'yuv420p',
        '-c:a',
        'aac',
        '-b:a',
        '192k',
      )
    }
    if (core.exec(...args, output) !== 0) throw Error('conversion')
    const bytes = fs.readFile(output)
    if (!bytes.length) throw Error('conversion')
    postMessage({ bytes }, [bytes.buffer])
  } catch (err) {
    postMessage({
      error:
        err.message === 'engine'
          ? 'No se pudo cargar el conversor. Revisa tu conexión.'
          : 'El navegador no pudo convertir este archivo. Comprueba que incluya la pista elegida o prueba con la app.',
    })
  }
}
