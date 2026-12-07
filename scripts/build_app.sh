#!/bin/bash
# Build "Stock Screener.app" (macOS) with PyInstaller. Output: dist/Stock Screener.app
set -e
cd "$(dirname "$0")/.."
PY=${PY:-.venv-ui/bin/python}
$PY -m pip install -q pyinstaller
$PY -m PyInstaller --noconfirm --clean --windowed --name "Stock Screener" \
  --osx-bundle-identifier com.rushi.stockscreener \
  --add-data "config/universes:config/universes" \
  --add-data "scanners:scanners" \
  --collect-submodules scanners --collect-submodules core --collect-submodules shared \
  --collect-submodules data --collect-submodules ui --collect-submodules config \
  --hidden-import yfinance --hidden-import openpyxl --hidden-import pyqtgraph \
  --exclude-module tkinter --exclude-module matplotlib \
  gui.py
echo "Built: dist/Stock Screener.app"
