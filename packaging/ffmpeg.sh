#!/usr/bin/env bash
# Build the standalone encoders and probe from the same sources on both platforms.
set -euo pipefail
root="$PWD/build/codecs"
prefix="$root/prefix"
mkdir -p "$prefix" "$root/sources" build/tools
out="$PWD/build/tools"
cd "$root"

fetch() {
    local archive="sources/$1"
    if [[ ! -f "$archive" ]]; then
        curl -fsSL --retry 3 -o "$archive" "$2"
    fi
    echo "$3  $archive" | shasum -a 256 --check
    tar -xf "$archive"
}

fetch ffmpeg-9.1.tar.xz https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz \
    1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
fetch lame-3.100.tar.gz https://deb.debian.org/debian/pool/main/l/lame/lame_3.100.orig.tar.gz \
    ddfe36cab873794038ae2c1210557ad34857a4b6bdc515785d1da9e175b1da1e
fetch dav1d-1.5.3.tar.xz https://download.videolan.org/pub/videolan/dav1d/1.5.3/dav1d-1.5.3.tar.xz \
    732010aa5ef461fa93355ed2c6c5fedb48ddc4b74e697eaabe8907eaeb943011
fetch x264.tar.gz https://codeload.github.com/mirror/x264/tar.gz/31e19f92f00c7003fa115047ce50978bc98c3a0d \
    d053c9d86988d6bc78237ca5205865c5ddf99c98ef4cd9927eec8f6d388f6dd9

export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig"
if [[ "$(uname)" == Darwin ]]; then
    jobs=$(sysctl -n hw.ncpu)
    export MACOSX_DEPLOYMENT_TARGET=13.0
    host="$(uname -m)-apple-darwin"
    host="$(echo "$host" | sed 's/arm64/aarch64/')"
    lame_args=("--build=$host" "--host=$host" "CFLAGS=-O2 -Wno-error=implicit-function-declaration")
    x264_args=("--host=$host")
    ffmpeg_args=(--enable-securetransport --enable-videotoolbox)
    ext=""
else
    jobs=$(nproc)
    host=x86_64-w64-mingw32
    lame_args=("--host=$host" "CC=$host-gcc")
    x264_args=("--host=$host" "--cross-prefix=$host-")
    ffmpeg_args=(--target-os=mingw32 --arch=x86_64 "--cross-prefix=$host-" --enable-cross-compile
        --pkg-config=pkg-config --enable-schannel --extra-ldflags=-static)
    ext=".exe"
fi

(
    cd lame-3.100
    ./configure --prefix="$prefix" --disable-frontend --disable-shared --enable-static "${lame_args[@]}"
    make -j"$jobs" install
)
(
    cd x264-*
    ./configure --prefix="$prefix" --enable-static --disable-cli --disable-opencl "${x264_args[@]}"
    make -j"$jobs" install
)
(
    cd dav1d-1.5.3
    if [[ -n "$ext" ]]; then
        set -- --cross-file package/crossfiles/x86_64-w64-mingw32.meson
    else
        set --
    fi
    meson setup out --prefix "$prefix" --libdir lib --default-library static --buildtype release \
        -Denable_tools=false -Denable_tests=false -Denable_docs=false "$@"
    meson install -C out
)
(
    cd ffmpeg-9.1
    ./configure --prefix="$prefix" --disable-autodetect --disable-doc --disable-debug \
        --disable-ffplay --disable-avdevice --disable-shared --enable-static --enable-gpl \
        --enable-libdav1d --enable-libx264 --enable-libmp3lame \
        --extra-cflags="-I$prefix/include" --extra-ldflags="-L$prefix/lib" --pkg-config-flags=--static \
        --disable-encoders --enable-encoder=libx264,aac,libmp3lame,mjpeg,pcm_s16le \
        --disable-decoders --enable-decoder=h264,hevc,av1,libdav1d,vp8,vp9,mpeg4,mpeg2video,flv,wmv3,prores,mjpeg,png,webp,opus,aac,aac_latm,flac,mp3,mp3float,mp2,vorbis,alac,ac3,eac3,pcm_s16le,pcm_s24le,pcm_f32le \
        --disable-filters --enable-filter=scale,format,transpose,setsar,hflip,vflip,aresample,aformat,anull,anullsrc,null,color,crop,pad,fps,trim,atrim,setpts,asetpts,rotate,select,thumbnail \
        "${ffmpeg_args[@]}" || { tail -n 65 ffbuild/config.log; exit 1; }
    make -j"$jobs" ffmpeg"$ext" ffprobe"$ext"
    cp ffmpeg"$ext" ffprobe"$ext" "$out"
    cp COPYING.GPLv2 "$out/FFmpeg-GPL.txt"
)
cp lame-3.100/COPYING "$out/LAME-COPYING.txt"
cp dav1d-1.5.3/COPYING "$out/dav1d-COPYING.txt"
cp x264-*/COPYING "$out/x264-COPYING.txt"
