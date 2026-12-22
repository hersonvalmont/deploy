#!/bin/sh
# Baixa o leitor de texto (Tesseract, motor clássico, sem rede neural) para ocr/. Versões fixas.
# Uso: sh baixar-ocr.sh [pasta do scanner]
set -e
D=$(cd "${1:-$(dirname "$0")}" && pwd)/ocr; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; R=https://registry.npmjs.org
curl -fsS $R/tesseract.js/-/tesseract.js-6.0.1.tgz | tar xz -C "$T" package/dist/tesseract.min.js package/dist/worker.min.js
curl -fsS $R/tesseract.js-core/-/tesseract.js-core-6.0.0.tgz | tar xz -C "$T" package/tesseract-core.wasm.js package/tesseract-core-simd.wasm.js
curl -fsS $R/@tesseract.js-data/por/-/por-1.0.0.tgz | tar xz -C "$T" package/4.0.0/por.traineddata.gz
mkdir -p "$T/ocr"; find "$T/package" -type f -exec mv {} "$T/ocr/" \;
cd "$T/ocr"; sha256sum -c <<'SOMAS'
10fff78484067759c43028a02a72d76d0b90eb17302bb23b58a9ec5410bc928b  tesseract.min.js
38645599043239c0eb6db08a6504a92dcdc292200535f3e9339cd77c4443b842  worker.min.js
e66872f6a76f5ad414d73d21512245df0de3060ad4871a97c47efceaab27b955  tesseract-core.wasm.js
3b0678c47a8dea6abb931b214171c08b742a5b9a9fcbbb1a028a08d5de6e9d4c  tesseract-core-simd.wasm.js
3f5feea9dfc39106c92348089097a39bec66e9d6d09ca49befebb0bb60947374  por.traineddata.gz
SOMAS
mkdir -p "$D"; cp ./* "$D/"; chmod 755 "$D"; chmod 644 "$D"/*
