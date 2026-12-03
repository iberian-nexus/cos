#!/bin/bash
# AI-CoS F2 — Instalador del pipeline local (ejecutar UNA vez en Terminal de macOS)
set -e

SCRIPTS_DIR="$(cd "$(dirname "$0")" && pwd)"
AICOS_LOCAL="$HOME/.aicos"
PLIST_LABEL="com.aicos.pipeline"
PLIST_PATH="$HOME/Library/LaunchAgents/$PLIST_LABEL.plist"

echo "== AI-CoS F2 installer =="
echo "Scripts: $SCRIPTS_DIR"

mkdir -p "$AICOS_LOCAL/tokens"
chmod 700 "$AICOS_LOCAL" "$AICOS_LOCAL/tokens"

if [ ! -f "$AICOS_LOCAL/client_secret.json" ]; then
  CANDIDATE=$(ls -t "$HOME/Downloads"/client_secret*.json 2>/dev/null | head -1 || true)
  if [ -n "$CANDIDATE" ]; then
    cp "$CANDIDATE" "$AICOS_LOCAL/client_secret.json"
    chmod 600 "$AICOS_LOCAL/client_secret.json"
    echo "client_secret.json copiado desde Descargas."
  else
    echo "AVISO: no encuentro client_secret*.json en Descargas."
    echo "Descárgalo de Google Cloud Console y guárdalo como $AICOS_LOCAL/client_secret.json"
    echo "Luego vuelve a ejecutar este instalador."
    exit 1
  fi
fi

if [ ! -d "$AICOS_LOCAL/venv" ]; then
  echo "Creando entorno Python..."
  python3 -m venv "$AICOS_LOCAL/venv"
fi
"$AICOS_LOCAL/venv/bin/pip" install --quiet --upgrade pip
"$AICOS_LOCAL/venv/bin/pip" install --quiet pyobjc-framework-EventKit google-api-python-client google-auth-oauthlib
# Dependencias de ENTREGABLES (build_deliverable): sin esto el raíl de build cae con
# "No module named 'pptx'" y los jobs se apilan (incidente 11-12/08/2026).
# Dependencias que NO son de pip (transcripcion local de reuniones, 02/09/2026).
# Se instalan a mano con Homebrew; el instalador solo avisa si faltan:
#   brew install whisper-cpp ffmpeg
#   mkdir -p ~/.aicos/models && cd ~/.aicos/models && curl -o ggml-large-v3-q5_0.bin -L \
#     'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-q5_0.bin?download=true'
# Las rutas se fijan en config.json -> clave "whisper" (bin, ffmpeg, modelo).
# OJO: launchd corre con PATH minimo; /opt/homebrew/bin NO esta en el (L35).
for _b in /opt/homebrew/bin/whisper-cli /opt/homebrew/bin/ffmpeg; do
  [ -x "$_b" ] || echo "AVISO: falta $_b — la etapa 'reuniones' no transcribira (ver Handoff 5k)"
done
[ -d "$HOME/.aicos/models" ] || echo "AVISO: falta ~/.aicos/models con un modelo ggml-*.bin"

"$AICOS_LOCAL/venv/bin/pip" install --quiet python-pptx Pillow openpyxl matplotlib python-docx

echo ""
echo ">> Primer ciclo: macOS pedirá acceso al Calendario (acepta) y se abrirá el navegador"
echo ">> dos veces para autorizar EPH y WM (elige la cuenta correcta en cada una)."
echo ""
cd "$SCRIPTS_DIR"
"$AICOS_LOCAL/venv/bin/python" run_pipeline.py

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$PLIST_LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$AICOS_LOCAL/venv/bin/python</string>
    <string>$SCRIPTS_DIR/run_pipeline.py</string>
  </array>
  <key>WorkingDirectory</key><string>$SCRIPTS_DIR</string>
  <key>StartInterval</key><integer>600</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardErrorPath</key><string>$AICOS_LOCAL/launchd.err.log</string>
  <key>StandardOutPath</key><string>$AICOS_LOCAL/launchd.out.log</string>
</dict></plist>
EOF
launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"

echo ""
echo "== Instalación completa. El pipeline arranca cada 10 min (completa cada 30, ligera entre medias L-V 08-20). =="
echo "Log: $AICOS_LOCAL/pipeline.log | Estado: AI-CoS/00_Global/pipeline_status.json"
echo "Revisa scripts/config.json: 'calendar_map' debe cubrir todos tus calendarios"
echo "(los no mapeados aparecen como SIN_MAPEAR en availability.json)."
