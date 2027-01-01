QaesDownloader Android · Hecho por QAES
https://github.com/qaesholding/qaes-downloader/tree/main/android

Código propio de QAES bajo licencia MIT. La distribución Android incluye componentes
con licencias independientes, incluido software GPL. Puedes estudiar, modificar y
redistribuir la aplicación respetando las licencias de cada componente. No se ofrece
garantía. El texto de las licencias se incluye aquí y en android/licenses.

Componentes y fuentes

- Código compartido media.py y código Android · QAES y colaboradores · MIT.
- Python 3.12, QuickJS y herramientas FFmpeg para Android se extraen de los paquetes
  binarios de youtubedl-android 0.18.1. Código, avisos y recetas de compilación
  https://github.com/yausername/youtubedl-android/tree/0.18.1
  https://github.com/yausername/youtubedl-android/blob/0.18.1/BUILD_PYTHON.md
  https://github.com/yausername/youtubedl-android/blob/0.18.1/BUILD_FFMPEG.md
  Paquetes library y ffmpeg en https://repo.maven.apache.org/maven2/io/github/junkfood02/youtubedl-android/
  Se conservan los ejecutables y las bibliotecas nativas originales. Las clases Java y
  Kotlin del envoltorio de youtubedl-android no se distribuyen en este APK.
- FFmpeg, x264, LAME y bibliotecas de Termux · GPL, LGPL y otras licencias de origen
  https://github.com/termux/termux-packages/tree/master/packages
  https://ffmpeg.org/ · https://code.videolan.org/videolan/x264 · https://lame.sourceforge.io/
- CPython · Python Software Foundation · https://github.com/python/cpython/tree/3.12
- QuickJS · MIT · https://github.com/quickjs-ng/quickjs
- OpenSSL · Apache 2.0 · https://github.com/openssl/openssl
- yt-dlp 2026.12.12 y yt-dlp-ejs 0.9.0 · Unlicense
  https://github.com/yt-dlp/yt-dlp/tree/2026.12.12
  https://github.com/yt-dlp/ejs/tree/0.9.0
- Plus Jakarta Sans · SIL Open Font License 1.1 · https://github.com/tokotype/PlusJakartaSans

Puedes consultar los archivos exactos, las versiones y las instrucciones de generación
del APK en android/build.py y android/README.md. Los nombres de las plataformas y
sus marcas pertenecen a sus respectivos titulares.
