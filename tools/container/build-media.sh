#!/bin/bash
# Builds the slim FFmpeg and dav1d that bridge/media links against (M5.3), from the pinned tarballs that
# `tools/kd fetch` put in cache/downloads, into build/media. The versions and checksums are the ones of
# platform/pins.toml: FFmpeg 7.1 and dav1d 1.5.0. Run in the media image by `tools/kd build`.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
DOWNLOADS="$ROOT/cache/downloads"
PREFIX="$ROOT/build/media"
FFMPEG=ffmpeg-7.1
FFMPEG_SHA=40973d44970dbc83ef302b0609f2e74982be2d85916dd2ee7472d30678a7abe6
DAV1D=dav1d-1.5.0
DAV1D_SHA=14bd6f5157808ed9aedcafbe50df689d304fd4810ac20be6eec1ab037436afd6

if [ -f "$PREFIX/lib/libavcodec.a" ] && [ -f "$PREFIX/lib/libavformat.a" ] \
    && [ -f "$PREFIX/lib/libdav1d.a" ] && [ -f "$PREFIX/licenses/ffmpeg-COPYING.LGPLv2.1" ]; then
    echo "media: FFmpeg and dav1d are already built in build/media"
    exit 0
fi

mkdir -p "$PREFIX/licenses"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

unpack() {
    local name=$1 sha=$2
    echo "$sha  $DOWNLOADS/$name.tar.xz" | sha256sum -c -
    tar xf "$DOWNLOADS/$name.tar.xz"
}

unpack "$DAV1D" "$DAV1D_SHA"
cd "$DAV1D"
meson setup build --buildtype release --default-library static -Dprefix="$PREFIX" -Dlibdir=lib \
    -Denable_tools=false -Denable_tests=false -Denable_asm=true >"$WORK/build.log" 2>&1 \
    || { tail -30 "$WORK/build.log"; exit 1; }
ninja -C build install >>"$WORK/build.log" 2>&1 || { tail -30 "$WORK/build.log"; exit 1; }
cp COPYING "$PREFIX/licenses/dav1d-COPYING"

cd "$WORK"
unpack "$FFMPEG" "$FFMPEG_SHA"
cd "$FFMPEG"
# Decoders and demuxers only, LGPL, no network, no encoders, no programs. dav1d decodes AV1 on the
# processor; VA-API decodes on the chip where there is one. The demuxers take films and music files apart
# (M5.4); the bytes come from our own reader (bridge/media/demux.c), so no protocol is built in.
PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig" ./configure \
    --prefix="$PREFIX" \
    --disable-everything \
    --disable-gpl --disable-nonfree --disable-version3 \
    --disable-network --disable-autodetect \
    --disable-programs --disable-doc \
    --disable-avdevice --disable-avfilter \
    --enable-avcodec --enable-avformat --enable-avutil --enable-swscale --enable-swresample \
    --enable-static --disable-shared --enable-pic --disable-x86asm \
    --enable-vaapi \
    --enable-hwaccel=h264_vaapi,hevc_vaapi,vp8_vaapi,vp9_vaapi,av1_vaapi,mpeg2_vaapi \
    --enable-libdav1d \
    --enable-decoder=h264,hevc,vp8,vp9,libdav1d,mpeg4,h263,mpeg2video,mjpeg \
    --enable-decoder=aac,mp3,mp3float,flac,vorbis,opus,alac,ac3,eac3,amrnb,amrwb \
    --enable-decoder=pcm_s16le,pcm_s16be,pcm_u8,pcm_s24le,pcm_s32le,pcm_f32le,pcm_alaw,pcm_mulaw \
    --enable-parser=h264,hevc,vp8,vp9,av1,aac,aac_latm,mpeg4video,mpegvideo,mjpeg,flac,opus,vorbis \
    --enable-parser=mpegaudio,ac3,eac3 \
    --enable-demuxer=mov,matroska,ogg,mp3,flac,wav,aac,mpegts,ivf,h264,hevc,mpegvideo,avi,mjpeg \
    --enable-bsf=h264_mp4toannexb,hevc_mp4toannexb,aac_adtstoasc >"$WORK/build.log" 2>&1 \
    || { tail -30 "$WORK/build.log"; exit 1; }
make -j"$(nproc)" >>"$WORK/build.log" 2>&1 || { tail -30 "$WORK/build.log"; exit 1; }
make install >>"$WORK/build.log" 2>&1 || { tail -30 "$WORK/build.log"; exit 1; }
cp COPYING.LGPLv2.1 "$PREFIX/licenses/ffmpeg-COPYING.LGPLv2.1"
cp COPYING.LGPLv3 "$PREFIX/licenses/ffmpeg-COPYING.LGPLv3"
cp "$ROOT/tools/container/build-media.sh" "$PREFIX/licenses/build-media.sh"
echo "media: FFmpeg 7.1 and dav1d 1.5.0 built in build/media"
