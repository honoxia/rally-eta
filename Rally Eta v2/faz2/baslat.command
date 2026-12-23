#!/bin/bash
# Rally ETA'yı Claude'dan bağımsız başlatır. Çift tıklayın; bu pencere açık kaldıkça uygulama çalışır.
cd "$(dirname "$0")" || exit 1
PYTHON="../../.venv/bin/python"
if lsof -nP -iTCP:8501 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Uygulama zaten çalışıyor: http://localhost:8501"
  open "http://localhost:8501"
  exit 0
fi
echo "Rally ETA başlatılıyor: http://localhost:8501  (durdurmak için bu pencereyi kapatın)"
exec caffeinate -i "$PYTHON" -m streamlit run streamlit_app.py --server.port 8501
