#!/bin/sh
# Build GNU LibreDWG's converters into $1/bin and unpack its sample drawings into $1/samples.
# The source is checked against a pinned SHA-256. Needs a C compiler, make, pkg-config, curl and xz.
set -eu
dest="${1:-/opt/libredwg}"
version=0.15
sum=fa24ad4798fcb68ac3432bc6658f037a58d094bde764fa2ca32d86a25266b48d
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
curl -fsSL -o "$work/src.tar.xz" \
  "https://github.com/LibreDWG/libredwg/releases/download/${version}/libredwg-${version}.tar.xz"
echo "${sum}  $work/src.tar.xz" | sha256sum -c -
tar -xJf "$work/src.tar.xz" -C "$work"
cd "$work/libredwg-${version}"
./configure --disable-shared --enable-static --disable-bindings --disable-python --disable-docs \
  --disable-werror --disable-dependency-tracking --enable-silent-rules > configure.log 2>&1 \
  || { tail -20 configure.log; exit 1; }
make -j"$(nproc)" -C src > make.log 2>&1 || { tail -30 make.log; exit 1; }
make -j"$(nproc)" -C programs dwg2dxf dxf2dwg >> make.log 2>&1 || { tail -30 make.log; exit 1; }
mkdir -p "$dest/bin" "$dest/samples"
cp programs/dwg2dxf programs/dxf2dwg "$dest/bin/"
strip "$dest/bin/dwg2dxf" "$dest/bin/dxf2dwg"
cp test/test-data/example_*.dwg test/test-data/example_*.dxf \
  test/test-data/sample_*.dwg test/test-data/sample_*.dxf "$dest/samples/"
"$dest/bin/dwg2dxf" --version
