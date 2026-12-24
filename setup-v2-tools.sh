#!/usr/bin/env bash
# Optional user-local OCR and Python language server, using the system APT metadata.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
umask 077
mkdir -p .cache/v2-tools/packages
cd .cache/v2-tools/packages
apt-get download libleptonica6 libtesseract5 tesseract-ocr-eng tesseract-ocr-fas tesseract-ocr \
    python3-docstring-to-markdown python3-parso python3-jedi python3-ujson python3-pylsp-jsonrpc python3-pylsp
for package in ./*.deb; do dpkg-deb -x "$package" ../root; done
