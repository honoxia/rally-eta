#!/bin/zsh
cd "${0:A:h}"
if [[ ! -x .venv/bin/python ]]; then
  print 'Projenin Python ortamı bulunamadı (.venv).'
  read '?Kapatmak için Enter: '
  exit 1
fi
print 'Ana uygulama: http://localhost:8501'
print 'Sol menüden WhatsApp / TOSFED Derece Kontrolü sayfasını seçin.'
exec .venv/bin/python -m streamlit run 'Rally Eta v2/faz2/streamlit_app.py' --server.address 127.0.0.1 --server.port 8501
