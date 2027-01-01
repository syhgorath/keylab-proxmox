#!/usr/bin/env bash
# keylab-dogrula.sh <arşiv> - paketi KeyLab'ın kendi doğrulayıcısıyla (imzasız) denetler; uyarı da hatadır.
#   Tek bilinen uyarı "önizleme ön koşulu yok": bu eylemlerin önizlemesi olmaz (denetimi motor yapar, onayı KeyLab sorar).
#   KEYLAB_BIN: hazır ikili. Yoksa KEYLAB_DIR'deki (varsayılan: yandaki sshpocket klasörü) kaynaktan geçici olarak derlenir.
set -euo pipefail
ARSIV="$1"; GECICI=$(mktemp -d); trap 'rm -rf "$GECICI"' EXIT
BIN="${KEYLAB_BIN:-}"
if [ -z "$BIN" ]; then
    KAYNAK="${KEYLAB_DIR:-$(cd "$(dirname "$0")/.." && pwd)/../sshpocket}/go"
    [ -f "$KAYNAK/go.mod" ] || { echo "HATA: KeyLab kaynağı yok ($KAYNAK). KEYLAB_DIR ya da KEYLAB_BIN verin" >&2; exit 1; }
    BIN="$GECICI/keylab"; (cd "$KAYNAK" && CGO_ENABLED=0 go build -trimpath -o "$BIN" .)
fi
mkdir "$GECICI/kok"
"$BIN" components -root "$GECICI/kok" validate "$ARSIV" --unsigned | tee "$GECICI/cikti"
if grep '⚠️' "$GECICI/cikti" | grep -v "salt okunur bir 'preview' ön koşulu yok" | grep -v '^Sonuç' >"$GECICI/uyari"; then echo "HATA: beklenmeyen uyarı:" >&2; cat "$GECICI/uyari" >&2; exit 1; fi
