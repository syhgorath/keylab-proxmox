#!/usr/bin/env python3
"""component.json, VERSION, CHANGELOG, README, rol varsayılanları ve playbook'lar birbirini tutuyor mu (python3 -I, yalnız standart kütüphane)."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
hata = []
oku = lambda p: (ROOT / p).read_text(encoding="utf-8")  # noqa: E731


def iste(kosul, ileti):
    if not kosul:
        hata.append(ileti)


c, surum, readme, defaults = json.loads(oku("component.json")), oku("VERSION").strip(), oku("README.md"), oku("roles/proxmox_motor/defaults/main.yml")
iste(c["version"] == surum, "VERSION ile component.json sürümü farklı")
iste(re.search(rf"^## \[{re.escape(surum)}\]", oku("CHANGELOG.md"), re.M), f"CHANGELOG.md'de [{surum}] başlığı yok")
for p in c["profiles"]:
    iste(p["id"] in readme, f"README profili anmıyor: {p['id']}")
for v in c["vars"]:
    if v["name"] != "proxmox_scan_dir":
        iste(re.search(rf'^{v["name"]}: ""$', defaults, re.M) and v.get("default") == "", f"{v['name']}: rol varsayılanı ya da bildirim boş değil")
kullanilan = set()
for ad, a in c["actions"].items():
    pb = a["cmd"].split()[-1]
    metin = oku(pb)
    kullanilan.add(pb)
    iste(f"`{ad}`" in readme, f"README eylemi anmıyor: {ad}")
    iste(a["outputs"]["prefix"] == f"SSHPOCKET_RESULT proxmox.{ad}", f"{ad}: sonuç öneki")
    iste(f'proxmox_result: "SSHPOCKET_RESULT proxmox.{ad}"\n' in metin, f"{pb}: proxmox_result {ad} olmalı")
    iste(a["requires_sudo"] and metin.count("  hosts:") == metin.count("  become: true\n"), f"{pb}: her oyun become: true olmalı (Proxmox komutları root ister)")
    iste(bool(a["effects"]) == ("proxmox_is:" in metin), f"{ad}: bildirilen etki playbook'la uyuşmuyor")
    iste("destructive" not in a["effects"] or a["confirm"] == "type-server-name" and not a.get("confirm_in_app"), f"{ad}: silen eylem sunucu adını sormalı")
iste(kullanilan == {f"playbooks/{p.name}" for p in (ROOT / "playbooks").glob("*.yml")}, "eylemi olmayan playbook ya da playbook'u olmayan eylem var")
if hata:
    print("\n".join("HATA: " + h for h in hata))
    sys.exit(1)
print("tutarlı")
