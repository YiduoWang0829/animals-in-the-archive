#!/bin/zsh
# panorama → cut-outs → room, for each work given (paid calls are cached in rooms/<id>/paid)
cd "$(dirname "$0")"
export SSL_CERT_FILE=$(../.venv/bin/python -I -c "import certifi;print(certifi.where())")
for w in "$@"; do
  echo "===== $w"
  ../.venv/bin/python -I panorama.py $w 2>&1 | grep -E "stage|done|Error|error|paid" 
  ../.venv/bin/python -I cutout.py $w 2>&1 | grep -E "score|Error|error"
  ../.venv/bin/python -I room_build.py $w 2>&1 | grep -E "paid|lifted|eye height|floor map|room |Error|error| at "
done
