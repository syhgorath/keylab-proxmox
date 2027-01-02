#!/usr/bin/env bash
# local-test.sh - push'tan önce yerel kontrol (GitArc "Test" düğmesi, elle ya da CI): quick | full
#   KeyLab ikilisi KEYLAB_BIN ile verilmezse yandaki sshpocket klasöründen bir kez derlenir. ansible-lint yoksa atlanır ve yazılır.
set -euo pipefail
cd "$(dirname "$0")/.."
die() { echo "HATA: $*" >&2; exit 1; }
KIP="${1:-quick}"
case "$KIP" in quick|full) ;; *) die "kullanım: $0 quick|full" ;; esac
LOG=$(mktemp -d); trap 'rm -rf "$LOG"' EXIT
ADLAR=()
basla() { # ad komut...: arka planda koşar, çıktısı bitince gösterilir
    local ad="$1" n=${#ADLAR[@]}; shift; ADLAR+=("$ad")
    ( if "$@" >"$LOG/$n" 2>&1 </dev/null; then echo "✓ $ad (${SECONDS} sn)"; else echo "::step::✖ $ad"; : > "$LOG/$n.dustu"; fi ) &
}
bitir() {
    local n dusen=0; wait
    for n in "${!ADLAR[@]}"; do
        [ -f "$LOG/$n.dustu" ] || continue
        dusen=$((dusen + 1)); echo; echo "===== DÜŞTÜ: ${ADLAR[$n]}"; { grep -nE -- 'FAIL|HATA|❌|rror' "$LOG/$n" || true; } | head -40; echo "----- son satırlar"; tail -30 "$LOG/$n"
    done
    [ "$dusen" = 0 ] || { echo; echo "HATA: $dusen grup düştü" >&2; exit 1; }
    echo "✓ Hepsi geçti (${SECONDS} sn)"
}
ANA=$(git worktree list --porcelain | sed -n '1s/^worktree //p')
for v in "${TEST_VENV:-}" "$PWD/.venv" "$ANA/.venv"; do if [ -n "$v" ] && "$v/bin/ansible-playbook" --version >/dev/null 2>&1; then export PATH="$v/bin:$PATH"; break; fi; done
command -v ansible-playbook >/dev/null || die "ansible yok: cd $ANA && python3.14 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements.txt (ya da TEST_VENV verin)"
if [ -z "${KEYLAB_BIN:-}" ]; then
    K="${KEYLAB_DIR:-$ANA/../sshpocket}/go"; [ -f "$K/go.mod" ] || die "KeyLab kaynağı yok: $K (KEYLAB_DIR ya da KEYLAB_BIN verin)"
    (cd "$K" && CGO_ENABLED=0 go build -trimpath -o "$LOG/keylab" .); export KEYLAB_BIN="$LOG/keylab"
fi
betik() { local f; for f in scripts/*.sh test/*.sh; do bash -n "$f" || return 1; done; shellcheck scripts/*.sh; }
sozdizimi() { local p; for p in playbooks/*.yml; do ansible-playbook --syntax-check -i test/inventory-local.yml "$p" || return 1; done; }
dogrula() { # commit'lenmemiş değişiklikler dahil: geçici bir index'ten arşiv
    local id t
    id="proxmox-$(tr -d '[:space:]' < VERSION)"
    export GIT_INDEX_FILE="$LOG/index"; git add -A && t=$(git write-tree) && git archive --format=tar.gz --prefix="$id/" -o "$LOG/$id.tar.gz" "$t"
    unset GIT_INDEX_FILE; scripts/keylab-dogrula.sh "$LOG/$id.tar.gz"
}
echo "::step::proxmox $KIP testi: gruplar paralel koşuyor"
basla "tutarlılık" python3 -I scripts/check-consistency.py
basla "KeyLab doğrulayıcısı" dogrula
for t in motor container degistirme gunluk sunucu playbook; do basla "$t" python3 -I test/test_motor.py "$t"; done
if command -v shellcheck >/dev/null; then basla "betikler (shellcheck)" betik; else echo "::step::shellcheck kurulu değil: ATLANDI"; fi
if [ "$KIP" = full ]; then
    basla "playbook sözdizimi" sozdizimi
    for t in script publish gitarc; do basla "yayın betiği: $t" bash "test/test_release_$t.sh"; done
    if command -v ansible-lint >/dev/null; then basla "ansible-lint" python3 -I scripts/ansible-lint-ci.py; else echo "::step::ansible-lint kurulu değil: ATLANDI (CI'da koşar)"; fi
fi
bitir
