#!/usr/bin/env python3
"""Proxmox motoru: okuma, güç, boyut, VM ve container açma, tamamlama, snapshot, yedek, silme (sahte pvesh/pvesm/qm/pct/genisoimage/openssl; sunucuya bağlanmaz, VM açmaz)."""
import base64
import hashlib
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib  # noqa: E402
from lib import check_eq as check  # noqa: E402

SCRIPT = (ROOT / "roles/proxmox_motor/files/motor.py").read_text(encoding="utf-8")
KISIM = (sys.argv[1:] or [""])[0]                       # motor | container | degistirme | gunluk | sunucu | playbook; verilmezse hepsi
PAROLA, OZET, PUB = "Gizli'{{ 1 }}\"parola", "$6$tuz$ozetozet", "ssh-ed25519 " + "A" * 68
FAKE = r'''#!/usr/bin/env python3
import json, os, re, shlex, shutil, sys
b, me, a = os.environ["B"], os.path.basename(sys.argv[0]), sys.argv[1:]
ilk = open(b + "/durum").read(); s = json.loads(ilk); V, C = s["vm"], s["ct"]
open(b + "/cagri", "a").write(me + " " + shlex.join(a) + "\n")
def bit(x=None, rc=0):
    if json.dumps(s) != ilk:                                                                    # motor okurken paralel çağırır: yalnız değişince ve tek adımda yazılır
        open(b + "/durum.%d" % os.getpid(), "w").write(json.dumps(s)); os.replace(b + "/durum.%d" % os.getpid(), b + "/durum")
    if x is not None: print(x if isinstance(x, str) else json.dumps(x))
    sys.exit(rc)
def ol(m): sys.stderr.write("uzun satir\n" + m + "\n"); bit(rc=2)
if " ".join([me] + a[:1]) in s.get("yanit", {}): ol(s["yanit"][" ".join([me] + a[:1])])
if me in s["bozuk"] or " ".join([me] + a[:1]) in s["bozuk"]: ol("bozuldu")
if me == "ping": bit(rc=0 if a[-1] in s.get("dolu", []) else 1)
if me == "openssl":
    open(b + "/openssl", "w").write(sys.stdin.read()); bit("$6$tuz$ozetozet")
if me == "genisoimage":
    shutil.copytree(a[-1], b + "/icerik", dirs_exist_ok=True); open(a[a.index("-o") + 1], "w").write("ISO"); bit()
if me == "pvesm" and a[0] == "free" and ":iso/" in a[1]:
    if s.get("silinmez"): bit(rc=s["silinmez"] - 1)
    s["iso"].remove(a[1]); bit()
if me == "pvesm" and a[0] == "free": s["yedek"] = [y for y in s["yedek"] if y["volid"] != a[1]]; bit()
if me == "pvesm" and a[0] == "extractconfig": ol("okunamadi") if s.get("ayarsiz") else bit("boot: order=scsi0\nnet0: virtio=BC:24:11:AA:00:01,bridge=vmbr0\n\n[ilk]\nnet0: virtio=BC:24:11:AA:00:07,bridge=vmbr0")
if me == "pvesm" and a[0] == "add":
    if s.get("nfsyok"): ol("create storage failed: " + (s["nfsyok"] if isinstance(s["nfsyok"], str) else "mount error"))
    if a[-1] == "--password": open(b + "/smbparola", "w").write(sys.stdin.readline()); a.pop()
    o = {a[i][2:]: a[i + 1] for i in range(3, len(a), 2)}
    s["ayarlar"].append({"storage": a[2], "type": a[1], **o}); s["depo"].append({"storage": a[2], "type": a[1], "active": 0 if s.get("nfspasif") else 1, "content": o["content"]}); bit()
if me == "pvesm" and a[0] == "set":
    o = {a[i][2:]: a[i + 1] for i in range(2, len(a), 2)}
    for d in s["ayarlar"] + s["depo"]: d.update(o if d["storage"] == a[1] else {})
    bit()
if me == "pvesm" and a[0] == "remove":
    if not s.get("kalir"): s["ayarlar"], s["depo"] = ([d for d in s[k] if d["storage"] != a[1]] for k in ("ayarlar", "depo"))
    bit()
if me == "umount": bit(rc=s.get("umountrc", 0))
if me == "pvesm": bit(b + "/iso/" + a[1].split("/")[1])
if me == "lvs": bit(s.get("lvs", "  root,\n  data,\n  vm-101-disk-0,data\n"))
if me == "zpool" and a[0] == "status": ol("yok") if s.get("zdurumsuz") else bit(s.get("zdurum", "no pools available") if "g" not in a[1] else "\n".join(re.sub(r"^(\t +)\S+", lambda m, n=n: m[1] + str(9000 + n), x) for n, x in enumerate(s.get("zdurum", "no pools available").split("\n"))) + s.get("zfazla", ""))
if me == "zpool" and a[0] == "replace":
    h, yeni = s.get("degismez"), os.path.realpath(b + a[3])[len(os.path.realpath(b)):]
    if h != "once" and not s.get("diskdolu"): next(d for d in s["diskler"] if d["devpath"] == yeni)["used"] = "ZFS"
    if h: sys.stderr.write("cannot replace: device is too small\n"); bit(rc=1)
    s["zpool"] = s.get("zpool", "") + "%s\t9G\n\t%s1\t9G\n" % (a[1], yeni); bit()
if me == "zpool": bit(s.get("zpool", ""))
if me == "zfs": bit(s.get("zfs", ""))
if me == "pvesh" and a[0] == "delete" and "/disks/" in a[1]:
    if s.get("yokolmaz"): print("TASK ERROR: target is busy"); bit()
    ad = s["ayarlar"][-1]["storage"]; s["ayarlar"].pop(); s["depo"] = [d for d in s["depo"] if d["storage"] != ad]
    if not s.get("diskdolu"): s["diskler"][2].pop("used")
    s["zpool"] = ""
    bit("UPID:x")
if me == "pvesh" and a[1].endswith("/content") and "--content" not in a: bit(s.get("icerik", []))
if me == "pvs": bit("".join("  %s %s\n" % tuple(x) for x in s.get("pvs", [["/dev/sda3", "pve"]])))
if me == "pvesh" and a[0] == "set" and a[1].endswith("/wipedisk"):
    if s.get("silinmezdisk"): print("TASK ERROR: wipe failed"); bit()
    next(d for d in s["diskler"] if d["devpath"] == a[3]).pop("used"); bit("UPID:x")
if me == "pvesh" and a[0] == "create" and "/disks/" in a[1]:
    ad, k2 = a[3], [d for d in s["diskler"] if d["devpath"] in a[5].split(",")]; h = s.get("hazirlanmaz")
    k = {"storage": ad, "type": "dir", "content": "images"}
    if h != "once": k2[-1]["used"] = "ext4"
    s["ayarlar"].append({**k, **({"disable": 1} if h else {})}); s["depo"].append({**k, "active": 0 if h else 1, "avail": 1, "total": 1})
    if h: sys.stderr.write("mke2fs 1.47\n"); print("TASK ERROR: mkfs failed"); bit()
    bit("UPID:x")
if me == "pvesh" and a[1].endswith("/disks/list"): ol("yok") if s.get("disksiz") else bit(s["diskler"])
if me == "pvesh" and a[0] == "set" and "/content/" in a[1]:
    for y in s["yedek"]:
        if a[1].endswith("/content/" + y["volid"]): y["protected"] = int(a[3])
    bit()
if me == "pvesh" and a[0] == "set":
    for z in s["zaman"]:
        if a[1] == "/cluster/backup/" + z["id"]: z["enabled"] = int(a[3])
    bit()
if me == "pvesh" and a[:2] == ["create", "/cluster/backup"]:
    s["zaman"].append({a[i][2:]: a[i + 1] for i in range(2, len(a), 2)}); bit()
if me == "systemctl" and a[-1] == "pve-guests": bit("active")
if me == "systemctl": bit(rc=0 if s.get("guncelleniyor") else 3)
if me == "systemd-run":
    json.dump(s, open(b + "/durum", "w")); k = a.index("/bin/sh"); os.environ.update(x[9:].split("=", 1) for x in a[:k] if x.startswith("--setenv="))
    if s.get("birimhata"): ol("Failed to start transient service unit")
    os.execv("/bin/sh", a[k:])
if me == "dpkg": bit(s.get("yarimpaket", "") if a[0] == "--audit" else None)
if me == "apt-get" and a[0] == "update":
    if s.get("depohata"): sys.stderr.write("W: x\nE: Failed to fetch %s  401 Unauthorized\nE: Some index files failed to download.\n" % s["depohata"]); bit(rc=100)
    bit()
if me == "apt-get" and a[0] == "-s": bit("".join("Inst %s [1] (2 x)\nConf %s (2 x)\n" % (p, p) for p in s.get("paket", [])) + "".join("Remv %s [1]\n" % p for p in s.get("kalkan", [])))
if me == "apt-get":
    print("Configuration file '/etc/ssh/sshd_config'\n ==> Modified\n ==> Keeping old config file as default.\n" + os.environ["DEBIAN_FRONTEND"])
    if s.get("kurhata"): print("E: Sub-process /usr/bin/dpkg returned an error code (1)"); bit(rc=100)
    s["paket"] = []; bit()
if me == "pvesh" and a[0] == "create" and a[1].endswith("/stopall"):
    secim = a[a.index("--vms") + 1].split(",") if "--vms" in a else {**V, **C}
    for n, v in {**V, **C}.items(): v["status"] = v["status"] if n in s.get("kapanmaz", []) or n not in secim else "stopped"
    bit()
if me == "pvesh" and a[0] == "create" and a[1].endswith("/startall"):
    for n in a[a.index("--vms") + 1].split(","): {**V, **C}[n]["status"] = "stopped" if n in s.get("acilmaz", []) else "running"
    bit()
if me == "pvesh" and a[0] == "delete": s["zaman"] = [z for z in s["zaman"] if z["id"] != a[1].split("/")[-1]]; bit()
if me in ("qm", "pct") and a[0] == "clone":
    k = V if me == "qm" else C
    k[a[2]] = {**k[a[1]], "name": a[4], "status": "stopped"}                                    # Proxmox kopyaya yeni MAC verir
    k[a[2]].update({x: re.sub(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", "BC:24:11:FF:00:0" + x[-1], str(y)) for x, y in k[a[1]].items() if re.fullmatch("net[0-9]", x)}); bit()
if me == "pvesh" and a[0] == "create":
    if s.get("indirhata"): print("TASK ERROR: checksum mismatch"); bit()
    s["iso"].append(a[1].split("/")[4] + ":iso/" + a[a.index("--filename") + 1]); bit("UPID:x")
if me == "pvesh":
    p = a[1]
    if p == "/nodes": ol("yok") if s.get("durumsuz") else bit([{"node": "baska", "cpu": 1}, {"node": "pve", "cpu": 0.126, "mem": 2 * 1024 ** 3, "maxmem": 16 * 1024 ** 3, "disk": 9 * 1024 ** 3, "maxdisk": 90 * 1024 ** 3, "uptime": 777}])
    if p.endswith("/apt/update"): ol("yok") if s.get("durumsuz") else bit([{"Package": "pve-manager", "OldVersion": "9.1.1", "Version": "9.1.2"}, {"Package": "yeni", "Version": "1"}])
    if p == "/cluster/backup": bit(s["zaman"])
    if p.endswith("/rrddata"): ol("yok") if s.get("durumsuz") else bit(s.get("rrd", []))
    if "/tasks/" in p: bit([{"n": n, "t": "satir %d" % n} for n in range(1, 21)])
    if p.endswith("/version"): bit({"version": "9.1.1", "release": "9.1"})
    if p.endswith("/tasks") and "active" in a: bit(s.get("suren", []))
    if p.endswith("/tasks"): ol("yok") if s.get("durumsuz") else bit([{"type": "vzdump", "id": "101", "user": "root@pam", "starttime": 50, "endtime": 60, "status": "job errors", "upid": "UPID:pve:0001:02:03:vzdump:101:root@pam:"}, {"type": "qmstart", "id": "101", "user": "root@pam", "starttime": 90, "status": "RUNNING"}])
    if p == "/cluster/nextid":
        if "--vmid" in a: bit(rc=2 if a[a.index("--vmid") + 1] in {**V, **C} else 0)
        bit(105)
    if p == "/storage": bit(s["ayarlar"])
    if p.endswith("/storage"): bit(s["depo"])
    if p.endswith("/content") and a[-3] == "backup": bit([y for y in s.get("yedek", []) if y["volid"].startswith(p.split("/")[4] + ":")])
    if p.endswith("/content") and a[-3] == "vztmpl": bit([{"volid": i} for i in s["sablon"] if i.startswith(p.split("/")[4] + ":")])
    if p.endswith("/aplinfo"): ol("liste yok") if s["liste"] is None else bit([{"template": i} for i in s["liste"]])
    if p.endswith("/interfaces"): bit([{"name": "lo", "ip-addresses": [{"ip-address": "127.0.0.1", "ip-address-type": "inet"}]}, {"name": "eth0", "ip-addresses": [{"ip-address": "fe80::1", "ip-address-type": "inet6"}, {"ip-address": "192.0.2.8", "ip-address-type": "inet"}]}])
    if p.endswith("/content"): bit([{"volid": i} for i in s["iso"] if i.startswith(p.split("/")[4] + ":")])
    if p.endswith("/network"): bit([{"iface": i, **({"cidr": "192.0.2.5/24", "gateway": "192.0.2.1"} if i == "vmbr0" else {})} for i in s["ag"]])
    if p.endswith(("/qemu", "/lxc")):
        k = V if p.endswith("/qemu") else C
        bit([{"vmid": int(n) if k is V else n, "name": v.get("name", ""), "tags": v.get("tags", ""), "status": v["status"], "cpus": 2, "maxmem": 4 * 1024 ** 3, "mem": 1024 ** 3, "maxdisk": 80 * 1024 ** 3, "uptime": 90,
              **({"template": 1} if v.get("template") else {})} for n, v in k.items()])
    if p.endswith("/config"): bit({k: x for k, x in {**V, **C}[p.split("/")[4]].items() if k not in ("status", "kurulu")})
if me in ("qm", "pct") and a[0] in ("start", "stop", "shutdown", "reboot", "destroy"):
    k = V if me == "qm" else C
    if a[0] == "destroy": del k[a[1]]; bit()
    k[a[1]]["status"] = "running" if a[0] in ("start", "reboot") else "stopped"; bit()
if me == "vzdump":
    if s.get("dump"): sys.stderr.write(s["dump"]); bit(rc=255)
    bit()
if me == "qmrestore" or a[0] == "restore":
    k, n, y = (V, a[1], a[0]) if me == "qmrestore" else (C, a[1], a[2])
    if n in k and "--force" not in a: ol("dolu")
    k[n] = {**k.get(n, {"name": s["yedekadi"], **s.get("yedekkonuk", {})}), "status": "stopped", "kaynak": y}; bit()
if me in ("qm", "pct") and a[0] == "resize": bit()
if a[:2] == ["disk", "move"] or a[0] == "move-volume":
    a = a[1:] if a[0] == "disk" else a; k = (V if me == "qm" else C)[a[1]]
    if s.get("tasinmaz"): ol("no space left on device")
    eski = k[a[2]].split(",")[0]; k[a[2]] = k[a[2]].replace(eski, a[3] + ":vm-%s-disk-9" % a[1])
    if s.get("eskikalir"): k["unused0"] = eski
    bit()
if me == "pveam": bit()
if me == "pct" and a[0] == "create":
    C[a[1]] = {"status": "stopped", "kaynak": a[2], **{a[i][2:]: a[i + 1] for i in range(3, len(a), 2)}}; C[a[1]]["name"] = C[a[1]]["hostname"]; bit()
if me == "pct" and a[0] == "exec":
    k = os.path.basename(a[3])
    if k == "bash": open(b + "/betik", "w").write(sys.stdin.read()); bit()
    bit(s["icerde"].get(k) or "", 0 if s["icerde"].get(k) is not None else 1)
if me == "qm" and a[0] == "unlink":
    if s.get("silinmez"): bit()
    del V[a[1]][a[3]]; bit()
if me == "pct" and a[0] == "set" and a[2] == "--delete":
    x = C[a[1]].pop(a[3])
    if a[3].startswith("mp"): C[a[1]]["unused0"] = x.split(",")[0]
    bit()
if me == "pct" and a[0] == "set" and a[2] == "--description": C[a[1]]["description"] = a[3]; bit()
if me == "pct" and a[0] == "set":
    C[a[1]].update({a[i][2:]: a[i + 1] for i in range(2, len(a), 2)}); C[a[1]]["name"] = C[a[1]].get("hostname", C[a[1]]["name"]); bit()
if me in ("qm", "pct") and a[0] in ("snapshot", "rollback", "delsnapshot"):
    if s.get("snaphata"): ol(s["snaphata"])
    bit()
if me == "qm":
    n = a[2] if a[0] == "guest" else a[1]
    if a[0] == "create":
        V[n] = {"status": "stopped", **{a[i][2:]: a[i + 1].replace("virtio,", "virtio=BC:24:11:AA:00:01,") for i in range(2, len(a), 2)}}; bit()
    if a[0] == "status": bit("status: " + V[n]["status"])
    if a[0] == "set": V[n].update({a[i][2:]: a[i + 1] for i in range(2, len(a), 2)}); bit()
    if a[0] == "agent": bit(rc=0 if V[n]["status"] == "running" and V[n].get("kurulu") else 2)
    if a[:2] == ["guest", "cmd"]: bit(s["ip"])
    if a[:2] == ["guest", "exec"]:
        k = a[a.index("--") + 1]
        if not " ".join(a).isascii(): ol("VM " + n + " qga command 'guest-exec' failed - got timeout")   # gerçek Proxmox harf sayısı kadar bayt yazar: mesajın sonu kesilir
        if k == "/bin/sh" and any("machine-id" in x for x in a): open(b + "/betik", "w").write(V[n].get("net0", "") + " | " + " ".join(a[a.index("sh") + 1:])); bit({"exitcode": s.get("kimlikrc", 0), "exited": 1, "err-data": "kotu"})
        if k == "/bin/sh" and any("mkfs" in x for x in a): open(b + "/betik", "w").write(" ".join(a[a.index("sh") + 1:])); bit({"exitcode": s.get("baglarc", 0), "exited": 1, "err-data": s.get("baglaerr", "x\ndisk-dolu\n")})
        if k == "/bin/sh" and any("boyut-gorunmedi" in x for x in a): open(b + "/betik", "w").write(" ".join(a[a.index("sh") + 1:])); bit({"exitcode": s.get("ekrc", 0), "exited": 1, "err-data": "fs-buyumedi\n"})
        if k == "/bin/sh" and any("by-uuid" in x for x in a): open(b + "/fstab", "w").write(a[-1]); bit({"exitcode": s.get("fstabrc", 0), "exited": 1, "err-data": "fstab-dolu\n"})
        if k == "/bin/sh" and any("findmnt -nro" in x for x in a): bit({"exitcode": 0, "exited": 1, "out-data": s.get("nerede", "")})
        if k == "/bin/sh" and any("pci/rescan" in x for x in a): bit({"exitcode": 0, "exited": 1})
        if k == "/bin/sh":
            if s.get("buyumez"): bit({"exitcode": 1, "exited": 1, "err-data": "x\nFAILED: kotu\n"})
            s["icerde"]["lsblk"] = s["buyumus"]; bit({"exitcode": 0, "exited": 1})
        out = s["icerde"].get(os.path.basename(k) + ("fstab" if "--fstab" in a and "findmntfstab" in s["icerde"] else ""))
        bit({"exitcode": 0 if out is not None else 1, "exited": 1, "out-data": out or ""})
ol("beklenmeyen: " + me + " " + shlex.join(a))
'''
SPEC = "no=105 ad=web1 kullanici=ayse tur=docker cekirdek=2 bellek=4 disk=80 depo=local-lvm iso=local:iso/ubuntu-26.04-live-server-amd64.iso ag=vmbr0 duzen=lvm root=20 var=35 log=5 audit=3 vartmp=2 home=5 swap=2"
TEK = SPEC.split(" duzen=")[0].replace("disk=80", "disk=4").replace("bellek=4", "bellek=1") + " duzen=tek"
UBU, DEB = "ubuntu-26.04-standard_26.04-1_amd64.tar.zst", "debian-13-standard_13.1-2_amd64.tar.zst"
CT = f"no=105 ad=dns2 kullanici=ayse cekirdek=1 bellek=512 disk=8 depo=local-lvm sablon={UBU} ag=vmbr0"
GIB = 1024 ** 3
Y101, Y102, Y777 = ("local:backup/vzdump-%s-2026_12_31-01_02_03.%s.zst" % x for x in (("qemu-101", "vma"), ("lxc-102", "tar"), ("lxc-777", "tar")))
PBS = "local:backup/vm/101/2026-12-31T01:02:03Z"


def lsblk(**x):
    m = {"/boot/efi": 1, "/boot": 2, "/": 20, "/var": 35, "/var/log": 5, "/var/log/audit": 3, "/var/tmp": 2, "/home": 5, "[SWAP]": 2, **x}
    return "".join('NAME="sda%d" TYPE="%s" PKNAME="sda" SIZE="%d" MOUNTPOINT="%s"\n' % (n, "part" if y.startswith("/boot") else "lvm", g * GIB, y) for n, (y, g) in enumerate(m.items(), 1))


def diskli(disk, parca, **x):
    """lsblk çıktısı + disk (GB) ve son bölümü (GB)"""
    return 'NAME="sda" TYPE="disk" PKNAME="" SIZE="%d" MOUNTPOINT=""\nNAME="sdb" TYPE="disk" PKNAME="" SIZE="%d" MOUNTPOINT=""\nNAME="sda9" TYPE="part" PKNAME="sda" SIZE="%d" MOUNTPOINT=""\n' % (disk * GIB, 500 * GIB, parca * GIB - 2 ** 21) + lsblk(**x)


with tempfile.TemporaryDirectory() as tmp:
    b = Path(tmp).resolve()
    for d in ("bin", "etc/pve/qemu-server", "etc/pve/lxc", "dev", "proc"):
        (b / d).mkdir(parents=True)
    for n in ("pvesh", "pvesm", "qm", "pct", "vzdump", "qmrestore", "pveam", "ping", "genisoimage", "openssl", "systemctl", "systemd-run", "apt-get", "dpkg", "umount", "pvs", "lvs", "zpool", "zfs"):
        (b / "bin" / n).write_text(FAKE.replace("/usr/bin/env python3", sys.executable), encoding="utf-8")
        (b / "bin" / n).chmod(0o755)
    (b / "proc/meminfo").write_text("MemTotal:       16000000 kB\n")
    (b / "proc/cpuinfo").write_text("processor\t: 0\nprocessor\t: 1\nprocessor\t: 2\nprocessor\t: 3\n")
    env = {**os.environ, "B": str(b), "MOTOR_ROOT": str(b), "MOTOR_DUGUM": "pve", "MOTOR_BEKLE": "0", "TMPDIR": str(b), "PATH": f"{b / 'bin'}:/usr/bin:/bin", "MOTOR_UBUNTU": (b / "ubuntu").as_uri()}

    def setup(**kw):
        shutil.rmtree(b / "iso", ignore_errors=True)
        shutil.rmtree(b / "icerik", ignore_errors=True)
        (b / "iso").mkdir()
        (b / "dev/kvm").touch()
        (b / "etc/pve/corosync.conf").unlink(missing_ok=True)
        (b / "cagri").write_text("")
        s = {"vm": {"101": {"status": "running", "name": "eski", "tags": "x"}, "900": {"status": "stopped", "name": "kalip", "template": 1}},
             "ct": {"102": {"status": "stopped", "name": "dns", "tags": "keylab-vm"}},
             "depo": [{"storage": "local", "active": 1, "content": "iso,vztmpl,backup", "avail": 9 * GIB, "total": 20 * GIB}, {"storage": "local-lvm", "active": 1, "content": "images,rootdir", "avail": 200 * GIB, "total": 300 * GIB},
                      {"storage": "nfs", "active": 0, "content": "images,iso", "avail": 900 * GIB, "total": 900 * GIB}],
             "iso": ["local:iso/ubuntu-26.04-live-server-amd64.iso", "local:iso/debian-13.iso", "local:iso/ubuntu-26.04-desktop-amd64.iso"], "ag": ["vmbr0"], "bozuk": [], "sablon": ["local:vztmpl/" + UBU, "local:vztmpl/alpine-3.22-default_20250617_amd64.tar.xz"], "liste": [UBU, DEB, "debian-11-standard_11.7-1_amd64.tar.zst", "debian-13-standard_13.1-2_arm64.tar.zst"],
             "ip": [{"name": "lo", "ip-addresses": [{"ip-address": "127.0.0.1", "ip-address-type": "ipv4"}]}, {"name": "docker0", "ip-addresses": [{"ip-address": "172.17.0.1", "ip-address-type": "ipv4"}]},
                    {"name": "ens18", "ip-addresses": [{"ip-address": "fe80::1", "ip-address-type": "ipv6"}, {"ip-address": "192.0.2.7", "ip-address-type": "ipv4"}]}],
             "icerde": {"lsblk": lsblk(), "sshd": "port 22\npasswordauthentication no\n", "systemctl": "", "cat": "ssh-ed25519 " + "A" * 68 + " root@web1\n"}}
        s["ayarlar"] = [{"storage": "local", "type": "dir", "path": "/var/lib/vz", "content": "iso,vztmpl,backup"}, {"storage": "local-lvm", "type": "lvmthin", "vgname": "pve", "thinpool": "data", "content": "images,rootdir"},
                        {"storage": "nfs", "type": "nfs", "server": "192.0.2.8", "export": "/eski", "content": "images,iso,snippets", "disable": 1}]
        s["diskler"] = [{"devpath": "/dev/sda", "model": "SISTEM", "serial": "S1", "size": 500 * GIB, "type": "ssd", "health": "PASSED", "used": "LVM"}, {"devpath": "/dev/sdb", "model": "YENI", "serial": "S2", "size": 931 * GIB, "type": "hdd", "health": "UNKNOWN"},
                        {"devpath": "/dev/sdc", "model": "ESKI", "serial": "S3", "size": 100 * GIB, "type": "usb", "used": "ntfs"}, {"devpath": "/dev/cciss/c0d0", "size": 1}]
        s["zaman"] = [{"id": "backup-1", "schedule": "sun 01:00", "storage": "local", "all": 1, "enabled": 0, "prune-backups": {"keep-last": "3"}, "next-run": 99}]
        s["yedekadi"], s["yedek"] = "eski", [{"volid": Y101, "ctime": 100, "size": 3 * GIB, "notes": "eski\nx"}, {"volid": Y102, "ctime": 300, "size": 5, "protected": 1}, {"volid": Y777, "ctime": 200}, {"volid": PBS, "ctime": 50, "notes": "pbs"},
                                              {"volid": "local:backup/../x.vma.zst"}, {"volid": "local:backup/vzdump-openvz-9-2020_01_01-00_00_00.tar"}]
        s.update(kw)
        (b / "durum").write_text(json.dumps(s))

    state = lambda: json.loads((b / "durum").read_text())  # noqa: E731
    calls = lambda: (b / "cagri").read_text()  # noqa: E731

    def degis(**kw):
        (b / "durum").write_text(json.dumps({**state(), **kw}))

    def run(is_, **kw):
        i = {"is": is_, "istek": SPEC, "anahtar": PUB, "parola": PAROLA, "konuk": "vm 105 web1", **kw}
        p = subprocess.run([sys.executable, "-I", "-"], input="ISTEK = " + json.dumps(json.dumps(i)) + "\n" + SCRIPT, capture_output=True, text=True, env=env, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def degistirdi():
        return [c for c in calls().splitlines() if re.match(r"(vzdump|qmrestore|pveam|systemd-run|apt-get (update|-y)|pvesh create|zpool replace|pvesm free|pvesh delete|pvesh set|pvesm (add|set|remove)|umount|(qm|pct) (clone|unlink|create|start|set|destroy|stop|shutdown|reboot|snapshot|rollback|delsnapshot|restore|resize|disk|move-volume))\b", c)] + [str(f.name) for f in (b / "iso").iterdir()]

    def kurulu(x=None, vmx=None, **kw):
        setup(**kw)
        run("kur")
        s = state()
        s["vm"]["105"].update({"status": "stopped", "kurulu": True, **(vmx or {})})
        s["icerde"].update(x or {})
        degis(**s)
        (b / "cagri").write_text("")

    conf = "#aciklama [sahte]\ncores: 2\nparent: son\n\n[PENDING]\ncores: 4\n\n[ilk]\n#snaptime: 9\ncores: 2\nsnaptime: 100\n\n[son]\nparent: ilk\nsnaptime: 200\nvmstate: local-lvm:vm-101-state-son\n\n[yarim]\nsnapstate: delete\nsnaptime: 150\n\n[vzdump]\nsnaptime: 300\n\n[special:cloudinit]\nsnaptime: 400\n"
    (b / "etc/pve/qemu-server/101.conf").write_text(conf)
    (b / "etc/pve/lxc/102.conf").write_text("arch: amd64\n\n[temiz]\nsnaptime: 50\n")

    if KISIM in ("", "motor"):
        print("-- okuma")
        setup()
        rc, out, err = run("oku")
        o = json.loads(out)
        check("okuma çalışır, şema sürümü yazılır", (0, 1, ""), (rc, o["schema"], err))
        check("etkin olmayan depo ve Ubuntu Server olmayan ISO listelenmez", ([{"name": "local-lvm", "free": 200, "total": 300}], ["local:iso/ubuntu-26.04-live-server-amd64.iso"], ["vmbr0"]), (o["stores"], o["isos"], o["bridges"]))
        check("sınırlar ve sıradaki numara", (True, False, 4, 15, "105"), (o["kvm"], o["cluster"], o["cores"], o["memory"], o["next"]))
        check("kalıp listelenmez; VM ve CT birlikte, kaynaklarıyla", [("vm", "101", "eski", True, 2, 4096, 1024, 80, 90), ("ct", "102", "dns", False, 2, 4096, 0, 80, 90)],
              [(g["kind"], g["id"], g["name"], g["running"], g["cores"], g["memory"], g["memoryUsed"], g["disk"], g["uptime"]) for g in o["guests"]])
        check("KeyLab'ın açmadığı konuk (etiketi taşısa da CT) bizim sayılmaz", [(False, ""), (False, "")], [(g["mine"], g["stage"]) for g in o["guests"]])
        check("okuma hiçbir şey değiştirmez", [], degistirdi())

        check("genel durum", {"cpu": 13, "memory": 16384, "memoryUsed": 2048, "disk": 90, "diskUsed": 9, "uptime": 777, "version": "9.1.1"}, o["node"])
        check("bütün depolar, etkin olmayan dahil", [("local", True, 9, 20, True), ("local-lvm", True, 200, 300, False), ("nfs", False, 900, 900, False)], [(d["name"], d["active"], d["free"], d["total"], d["iso"]) for d in o["storages"]])
        check("depoların yeri, içeriği, kullananları", [(False, "/var/lib/vz", ["iso", "vztmpl", "backup"], []), (False, "pve/data", ["images", "rootdir"], ["101"]), (True, "192.0.2.8:/eski", ["images", "iso"], [])], [(d["off"], d["where"], d["content"], d["used"]) for d in o["storages"]])
        check("görevler yeniden eskiye; sürenin durumu boş", [("qmstart", 90, 0, ""), ("vzdump", 50, 60, "job errors")], [(g["type"], g["start"], g["end"], g["status"]) for g in o["tasks"]])
        setup(durumsuz=True)
        rc, out, err = run("oku")
        check("genel durum alınamazsa okumanın gerisi sürer", (0, None, [], 2), (lambda o: (rc, o["node"], o["tasks"], len(o["guests"])))(json.loads(out)))

        print("-- ISO indirme")
        (b / "ubuntu/26.04").mkdir(parents=True, exist_ok=True)
        sums = b / "ubuntu/26.04/SHA256SUMS"
        liste = "".join("%s *ubuntu-%s-amd64.iso\n" % (h * 64, x) for h, x in (("a", "26.04-live-server"), ("b", "26.04.2-live-server"), ("c", "26.04.10-live-server"), ("d", "26.04.11-desktop")))
        sums.write_text(liste)
        yeni = "ubuntu-26.04.10-live-server-amd64.iso"
        setup()
        rc, out, err = run("isoindir", iso="26.04", depo="local")
        check("en yeni ara sürüm, Ubuntu'nun özetiyle iner", (0, True, True, True), (rc, "--filename " + yeni in calls(), "--checksum " + "c" * 64 + " --checksum-algorithm sha256" in calls(), "local:iso/" + yeni in state()["iso"]) if rc == 0 else (rc, out, err))
        (b / "cagri").write_text("")
        check("var olan ISO yeniden inmez", (0, True, []), (lambda x: (x[0], "zaten var" in x[1], degistirdi()))(run("isoindir", iso="26.04", depo="local")))
        setup(indirhata=True)
        check("özet tutmazsa (Proxmox 0 ile dönse de) hata", (1, True), (lambda x: (x[0], "checksum mismatch" in x[2]))(run("isoindir", iso="26.04", depo="local")))
        az = [{"storage": "local", "active": 1, "content": "iso", "avail": 3 * GIB, "total": 20 * GIB}]
        UB, qd = "local:iso/ubuntu-26.04-live-server-amd64.iso", b / "etc/pve/qemu-server"
        setup()
        rc, out, err = run("isosil", iso=UB)
        check("kullanılmayan ISO silinir", (0, True, [f"pvesm free {UB}"], False), (rc, "ISO silindi" in out, degistirdi(), UB in state()["iso"]) if rc == 0 else (rc, err))
        uzak = b / "etc/pve/nodes/obur/qemu-server"
        uzak.mkdir(parents=True, exist_ok=True)
        for ad, yer, metin, aranan in (("takılı", qd, f"name: x\nide2: {UB},media=cdrom,size=3G\n", "901 numaralı VM'e takılı"), ("seçeneksiz takılı", qd, f"ide2: {UB}\n", "takılı"), ("kümedeki öbür sunucuda", uzak, f"ide2: {UB},media=cdrom\n", "901 numaralı"),
                                       ("bekleyen değişiklikte", qd, f"ide2: none\n\n[PENDING]\nide2: {UB},media=cdrom\n", "takılı"), ("snapshot'ta", qd, f"ide2: none\n\n[ilk]\nide2: {UB},media=cdrom\n", "ilk snapshot'ı")):
            setup()
            (yer / "901.conf").write_text(metin)
            rc, out, err = run("isosil", iso=UB)
            (yer / "901.conf").unlink()
            check(f"ISO {ad}: silinmez", (1, True, []), (rc, aranan in err, degistirdi()) if aranan in err else (rc, err))
        setup()
        (qd / "901.conf").write_text(f"#eski {UB}\nide2: nas:iso/ubuntu-26.04-live-server-amd64.iso,media=cdrom\nide3: {UB}x\n")
        check("açıklama, başka depo ve benzer ad engel değildir", 0, run("isosil", iso=UB)[0])
        (qd / "901.conf").unlink()
        for v in ("", "26.04", "local:iso/debian-13.iso", "local:iso/ubuntu-26.04-desktop-amd64.iso", "local:iso/../" + UB[10:], UB + " x", "local:backup/x.iso", "yok" + UB[5:], UB.replace("26.04", "24.04")):
            setup()
            rc, out, err = run("isosil", iso=v)
            check(f"ISO silme reddi: {v!r}", (1, True, []), (rc, bool(err.strip()) and "Traceback" not in err, degistirdi()))
        for k in (1, 2):                                                            # 1: Proxmox 0 ile döner ama dosya durur
            setup(silinmez=k)
            check(f"silinemezse hata ({k})", (1, True), (lambda x: (x[0], "silindi" not in x[1]))(run("isosil", iso=UB)))
        for ad, kw, st, icerik, aranan in (("depo ISO tutamaz", {"depo": "local-lvm"}, {}, liste, "ISO tutamıyor"), ("etkin olmayan depo", {"depo": "nfs"}, {}, liste, "etkin değil"), ("yer yok", {}, {"depo": az}, liste, "3 GB boş"), ("sürüm değil", {"iso": "../26.04"}, {}, liste, "anlaşılamadı"),
                                           ("eski sürüm", {"iso": "22.04"}, {}, liste, "anlaşılamadı"), ("sayfa yok", {"iso": "28.04"}, {}, liste, "ulaşılamadı"), ("listede yok", {}, {}, "a" * 64 + " *../ubuntu-26.04-live-server-amd64.iso\n", "bulunamadı"), ("bozuk özet", {}, {}, "a" * 63 + " *ubuntu-26.04-live-server-amd64.iso\n", "bulunamadı")):
            setup(**st)
            sums.write_text(icerik)
            rc, out, err = run("isoindir", **{"iso": "26.04", "depo": "local", **kw})
            check(f"ISO reddi: {ad}", (1, True, []), (rc, aranan in err and "Traceback" not in err, degistirdi()) if aranan in err else (rc, err))
        sums.write_text(liste)

        print("-- açma")
        setup()
        rc, out, err = run("denetle")
        check("denetim yalnız gösterir", (0, True, []), (rc, "/var 35" in out and "boş 5" in out, degistirdi()))
        rc, out, err = run("kur")
        v = state()["vm"].get("105", {})
        check("VM açılır ve başlar", (0, "running", "web1", "keylab-vm", "4096", "local-lvm:80,discard=on,iothread=1", "local:iso/keylab-ayar-105.iso,media=cdrom", "order=scsi0;ide2"),
              (rc, v.get("status"), v.get("name"), v.get("tags"), v.get("memory"), v.get("scsi0"), v.get("ide3"), v.get("boot")))
        check("ayar ISO'su yalnız root'a açık", 0o600, (b / "iso/keylab-ayar-105.iso").stat().st_mode & 0o777)
        check("geçici klasör silinir", [], [p.name for p in b.glob("keylab-vm.*")])
        check("parola yalnız openssl'in stdin'inde", (PAROLA + "\n", False, False), ((b / "openssl").read_text(), PAROLA in calls(), PAROLA in out + err))
        check("parola özeti komut satırında ve çıktıda yok", (False, False), (OZET in calls(), OZET in out + err))
        ud = (b / "icerik/user-data").read_text()
        ai = lib.yaml.safe_load(ud)["autoinstall"]
        check("ayar dosyası", ("#cloud-config", {"hostname": "web1", "username": "ayse", "password": OZET}, {"install-server": True, "allow-pw": False, "authorized-keys": [PUB]}, "poweroff", {"size": 0}),
              (ud.split("\n")[0], ai["identity"], ai["ssh"], ai["shutdown"], ai["storage"]["swap"]))
        c = ai["storage"]["config"]
        lv = {x["name"]: x["size"] for x in c if x["type"] == "lvm_partition"}
        check("LVM boyutları istekle aynı", {"root": "20G", "var": "35G", "log": "5G", "audit": "3G", "vartmp": "2G", "home": "5G", "swap": "2G"}, lv)
        yollar = [x["path"] for x in c if x["type"] == "mount"]
        check("üst dizin önce bağlanır", True, all(yollar.index(u) < i for i, y in enumerate(yollar) for u in yollar if y and u and u != y and y.startswith(u.rstrip("/") + "/")))
        ids = set()
        for x in c:                                                                     # her başvuru önceden tanımlı
            for k in ("device", "volume", "volgroup"):
                if k in x:
                    check(f"başvuru {x['id']}", True, x[k] in ids)
            ids.add(x["id"])
        check("ikinci deneme dolu numarada durur", (1, True), (run("kur")[0], "dolu" in run("kur", istek=SPEC.replace("ad=web1", "ad=web2"))[2]))

        setup()
        rc, out, err = run("kur", istek=TEK)
        ud = (b / "icerik/user-data").read_text() if rc == 0 else "autoinstall: {storage: {config: []}}"
        c = lib.yaml.safe_load(ud)["autoinstall"]["storage"]["config"]
        check("4 GB diskte tek bölüm: LVM ve swap yok", (0, ["512M", -1], ["/", "/boot/efi"], False, "local-lvm:4,discard=on,iothread=1"),
              (rc, [x["size"] for x in c if x["type"] == "partition"], [x["path"] for x in c if x["type"] == "mount"], any("lvm" in x["type"] for x in c), state()["vm"].get("105", {}).get("scsi0")) if rc == 0 else (rc, err))
        setup()
        check("küçük diskte elle küçültülen bölümler kabul edilir", 0, run("kur", istek="no=105 ad=web1 kullanici=ayse tur=docker cekirdek=2 bellek=4 disk=12 depo=local-lvm iso=local:iso/ubuntu-26.04-live-server-amd64.iso ag=vmbr0 duzen=lvm root=2 var=1 log=1 audit=1 vartmp=1 home=1 swap=1")[0])

        print("-- reddedilenler (hiçbir şey yazılmaz)")
        S = SPEC.replace
        for ad, kw, st, bekle in [
            ("eksik alan", {"istek": S("tur=docker ", "")}, {}, "eksik"), ("bilinmeyen alan", {"istek": SPEC + " x=1"}, {}, "anlaşılamadı"), ("yinelenen alan", {"istek": SPEC + " no=106"}, {}, "anlaşılamadı"),
            ("kötü ad", {"istek": S("web1", "Web_1")}, {}, "Ad küçük"), ("ad seçenek olamaz", {"istek": S("web1", "--x")}, {}, "Ad küçük"), ("root", {"istek": S("ayse", "root")}, {}, "kullanıcı adı"), ("ISO yolu", {"istek": S("local:iso/", "local:iso/../")}, {}, "geçersiz"),
            ("depo enjeksiyonu", {"istek": S("local-lvm", "local-lvm,x")}, {}, "geçersiz"), ("bilinmeyen düzen", {"istek": TEK.replace("duzen=tek", "duzen=x")}, {}, "Düzen"), ("tek düzende bölüm", {"istek": TEK + " root=2"}, {}, "anlaşılamadı"), ("sıfır", {"istek": S("home=5", "home=0")}, {}, "pozitif"), ("taşan bölümler", {"istek": S("var=35", "var=40")}, {}, "sığmıyor"),
            ("fazla bellek", {"istek": S("bellek=4", "bellek=64")}, {}, "15 GB"), ("fazla çekirdek", {"istek": S("cekirdek=2", "cekirdek=5")}, {}, "4 işlemci"),
            ("özel anahtar", {"anahtar": "-----BEGIN OPENSSH " + "PRIVATE KEY-----"}, {}, "geçersiz"), ("açıklamalı anahtar", {"anahtar": PUB + " ayse@pc"}, {}, "geçersiz"), ("iki satır anahtar", {"anahtar": PUB + "\n" + PUB}, {}, "geçersiz"),
            ("kısa parola", {"parola": "kisa"}, {}, "12 karakter"), ("boş parola", {"parola": ""}, {}, "12 karakter"), ("satır sonlu parola", {"parola": "a" * 12 + "\nb"}, {}, "Parola"),
            ("var olan ad", {"istek": S("web1", "eski")}, {}, "zaten var"), ("dolu numara", {"istek": S("no=105", "no=101")}, {}, "dolu"), ("olmayan ISO", {}, {"iso": []}, "bulunamadı"), ("olmayan köprü", {}, {"ag": []}, "köprüsü yok"),
            ("bozuk pvesh", {}, {"bozuk": ["pvesh"]}, "bozuldu"), ("openssl", {}, {"bozuk": ["openssl"]}, "özeti üretilemedi"), ("genisoimage", {}, {"bozuk": ["genisoimage"]}, "üretilemedi"),
        ]:
            setup(**st)
            rc, out, err = run("kur", **kw)
            check(ad, (1, True, []), (rc, bekle in err and "Traceback" not in err, degistirdi()))
        for ad, hazirla, bekle in [("KVM yok", lambda: (b / "dev/kvm").unlink(), "sanallaştırması"), ("küme", (b / "etc/pve/corosync.conf").touch, "kümenin"), ("ayar ISO'su var", lambda: (b / "iso/keylab-ayar-105.iso").write_text("eski"), "üstüne yazılmadı")]:
            setup()
            hazirla()
            rc, out, err = run("kur")
            check(ad, (1, True, False), (rc, bekle in err, "qm create" in calls()))
        check("var olan ayar ISO'su korunur", "eski", (b / "iso/keylab-ayar-105.iso").read_text())
        setup(bozuk=["qm create"])
        rc, out, err = run("kur")
        check("VM açılamazsa ayar ISO'su kalmaz", (1, True, []), (rc, "bozuldu" in err, [f.name for f in (b / "iso").iterdir()]))
        setup(bozuk=["qm start"])
        rc, out, err = run("kur")
        check("başlamazsa söylenir, VM silinmez", (1, True, True), (rc, "başlatılamadı" in err, "105" in state()["vm"]))

        print("-- tamamlama")

        vm = lambda: next(g for g in json.loads(run("oku")[1])["guests"] if g["id"] == "105")  # noqa: E731
        kurulu()
        check("kapalı ve ayar ISO'su takılı: tamamlanacak", ("web1", "ayse", False, True, "finish", "", "", []), [vm()[k] for k in ("name", "user", "running", "mine", "stage", "ip", "hostKey", "checks")] and tuple(vm()[k] for k in ("name", "user", "running", "mine", "stage", "ip", "hostKey", "checks")))
        rc, out, err = run("bitir")
        v = state()["vm"]["105"]
        check("açılır, ISO'lar çıkar, ayar ISO'su silinir", (0, "running", "none,media=cdrom", "none,media=cdrom", []), (rc, v["status"], v["ide2"], v["ide3"], [f.name for f in (b / "iso").iterdir()]))
        r = vm()
        check("hazır: docker0 değil gerçek adres", (True, "ready", "192.0.2.7"), (r["running"], r["stage"], r["ip"]))
        check("parmak izi ve kontroller", (True, [("partitions", "ok"), ("ssh_password", "ok"), ("services", "ok")]), (r["key"] == r["hostKey"] and len(r["key"]) == 50, [(x["id"], x["result"]) for x in r["checks"]]))
        check("ikinci kez zararsız", (0, False), (run("bitir")[0], "qm set" in calls().split("qm agent")[-1]))
        degis(icerde={"lsblk": lsblk(**{"/var": 30}), "sshd": "passwordauthentication yes\n", "systemctl": "x.service loaded failed\n"})
        check("sorunlar görünür", [("partitions", "problem", "/var"), ("ssh_password", "problem", ""), ("services", "problem", "x.service")], [(x["id"], x["result"], x["text"]) for x in vm()["checks"]])
        degis(icerde={})
        check("okunamayan sorun sayılmaz", ["unreadable"] * 3, [x["result"] for x in vm()["checks"]])

        kurulu(vmx={"kurulu": False, "status": "running"})
        rc, out, err = run("bitir")
        check("kurulum sürerken dokunulmaz", (1, True, False, True), (rc, "sürüyor" in err, "qm set" in calls(), (b / "iso/keylab-ayar-105.iso").exists()))
        check("sürerken aşama", "installing", vm()["stage"])
        kurulu(vmx={"kurulu": False})
        rc, out, err = run("bitir")
        check("yanıt yoksa ISO'lar yerinde kalır", (1, True, False, True), (rc, "yanıt vermedi" in err, "qm set" in calls(), (b / "iso/keylab-ayar-105.iso").exists()))
        kurulu({"lsblk": 'SIZE="99" MOUNTPOINT="/target/var/log/audit"\n'})
        check("canlı kurulum ortamı kurulmuş sayılmaz", (1, False), (run("bitir")[0], "qm set" in calls()))
        kurulu()
        for k, kotu in (("vm 101 eski", "KeyLab'ın açtığı"), ("ct 102 dns", "KeyLab'ın açtığı"), ("vm 105 baska", "adı artık"), ("vm 1; id", "anlaşılamadı"), ("", "anlaşılamadı")):
            rc, out, err = run("bitir", konuk=k)
            check(f"başka konuğa dokunulmaz: {k!r}", (1, True, False), (rc, kotu in err, bool(re.search("^(qm|pct) (set|start)", calls(), re.M))))
        setup()
        run("kur", istek=TEK)
        s = state()
        s["vm"]["105"].update({"status": "stopped", "kurulu": True})
        s["icerde"]["lsblk"] = 'SIZE="%d" MOUNTPOINT="/boot/efi"\nSIZE="%d" MOUNTPOINT="/"\n' % (GIB // 2, 7 * GIB // 2)
        degis(**s)
        check("tek bölümlü VM tamamlanır ve bölümleri tamam görünür", (0, "ok"), (run("bitir")[0], vm()["checks"][0]["result"] if vm()["checks"] else None))
        kurulu(vmx={"ide3": "local:iso/baska.iso,media=cdrom"})
        check("başka ISO çıkarılmaz, silinmez", (0, False, True), (run("bitir")[0], "qm set" in calls(), (b / "iso/keylab-ayar-105.iso").exists()))

        print("-- güç")
        for tur, no, ad, komut in (("vm", "101", "eski", "qm"), ("ct", "102", "dns", "pct")):
            for is_, once, sonra, arg in (("start", "stopped", "running", ""), ("shutdown", "running", "stopped", " --timeout 120"), ("reboot", "running", "running", " --timeout 120"), ("stop", "running", "stopped", "")):
                setup()
                s = state()
                s[tur][no]["status"] = once
                degis(**s)
                rc, out, err = run("guc", konuk=f"{tur} {no} {ad}", guc=is_)
                check(f"{komut} {is_}", (0, sonra, [f"{komut} {is_} {no}{arg}"]), (rc, state()[tur][no]["status"], degistirdi()))
        setup()
        check("zaten çalışan yeniden başlatılmaz", (0, True, []), (lambda x: (x[0], "zaten çalışıyor" in x[1], degistirdi()))(run("guc", konuk="vm 101 eski", guc="start")))
        check("kapalı konuk durdurulmaz", (0, True, []), (lambda x: (x[0], "zaten kapalı" in x[1], degistirdi()))(run("guc", konuk="ct 102 dns", guc="stop")))
        for k, g, kotu in (("vm 101 yeni", "stop", "adı artık eski"), ("vm 101", "stop", "adı artık"), ("vm 102 dns", "start", "konuk yok"), ("vm 900 kalip", "start", "konuk yok"), ("kvm 101 eski", "stop", "anlaşılamadı"), ("vm 101;id eski", "stop", "anlaşılamadı"),
                           ("vm 101 eski", "destroy", "Güç işlemi"), ("vm 101 eski", "", "Güç işlemi")):
            rc, out, err = run("guc", konuk=k, guc=g)
            check(f"güç reddi: {k!r} {g!r}", (1, True, []), (rc, kotu in err, degistirdi()))
        setup(bozuk=["qm shutdown", "qm stop"])
        check("kapanmayan VM'de zorla durdurma önerilir", (1, True), (lambda x: (x[0], "Zorla durdur" in x[2]))(run("guc", konuk="vm 101 eski", guc="shutdown")))
        check("zorla durdurma hatasında önerilmez", (1, False), (lambda x: (x[0], "Zorla durdur" in x[2]))(run("guc", konuk="vm 101 eski", guc="stop")))

        print("-- snapshot")
        setup()
        o = {g["id"]: g["snapshots"] for g in json.loads(run("oku")[1])["guests"]}
        check("snapshot'lar yeniden eskiye; Proxmox'un kendi bölümleri listelenmez", [("son", 200, True, True), ("yarim", 150, False, False), ("ilk", 100, False, True)], [(s["name"], s["time"], s["ram"], s["ready"]) for s in o["101"]])
        check("CT'de de", [{"name": "temiz", "time": 50, "ram": False, "ready": True}], o["102"])
        for ad, is_, k, snap, komut in (("alma", "al", "vm 101 eski", "yeni-1", "qm snapshot 101 yeni-1"), ("çalışan konuk dönüşten sonra başlatılır", "don", "vm 101 eski", "ilk", "qm rollback 101 ilk --start 1"), ("yarım kalan silinebilir", "snapsil", "vm 101 eski", "yarim", "qm delsnapshot 101 yarim"),
                                       ("CT alma", "al", "ct 102 dns", "x_2", "pct snapshot 102 x_2"), ("kapalı CT kapalı kalır", "don", "ct 102 dns", "temiz", "pct rollback 102 temiz"), ("CT silme", "snapsil", "ct 102 dns", "temiz", "pct delsnapshot 102 temiz")):
            setup()
            rc, out, err = run(is_, konuk=k, snapshot=snap)
            check(ad, (0, True, [komut]), (rc, snap in out, degistirdi()))
        for is_, k, snap, kotu in (("al", "vm 101 eski", "ilk", "zaten var"), ("don", "vm 101 eski", "yok", "snapshot yok"), ("snapsil", "vm 101 eski", "temiz", "snapshot yok"), ("don", "vm 101 eski", "yarim", "yarım kalmış"), ("al", "vm 101 baska", "yeni", "adı artık"),
                                   *[("al", "vm 101 eski", x, "Snapshot adı") for x in ("", "a", "1a", "--start", "a b", "a;id", "a" * 41, "ad\n", "Current", "vzdump", "PENDING")], ("don", "vm 101 eski", "--start", "Snapshot adı")):
            setup()
            rc, out, err = run(is_, konuk=k, snapshot=snap)
            check(f"snapshot reddi: {is_} {snap!r}", (1, True, []), (rc, kotu in err and "Traceback" not in err, degistirdi()))
        for hata, is_, bekle in (("snapshot feature is not available", "al", "depo snapshot desteklemiyor"), ("can't rollback, 'ilk' is not most recent snapshot on 'x'", "don", "yalnız en yeni"), ("VM is locked (backup)", "al", "locked (backup)")):
            setup(snaphata=hata)
            rc, out, err = run(is_, konuk="vm 101 eski", snapshot="yeni" if is_ == "al" else "ilk")
            check(f"Proxmox'un nedeni görünür: {hata}", (1, True), (rc, bekle in err))
        setup()
        run("kur")
        check("kurulumu bitmemiş VM'de alınmaz", (1, True, False), (lambda x: (x[0], "kurulumu tamamlayın" in x[2], "qm snapshot" in calls()))(run("al", snapshot="yeni")))

        print("-- yedek")
        setup()
        o = json.loads(run("oku")[1])
        check("yedekler yeniden eskiye; tanınmayan adlar atlanır", [(Y102, "ct", "102", 300, 0, "", True), (Y777, "ct", "777", 200, 0, "", False), (Y101, "vm", "101", 100, 3072, "eski", False), (PBS, "vm", "101", 50, 0, "pbs", False)],
              [tuple(y[k] for k in ("vol", "kind", "guest", "time", "size", "note", "protected")) for y in o["backups"]])
        check("yedek ve container depoları", (["local"], ["local-lvm"]), ([d["name"] for d in o["backupStores"]], [d["name"] for d in o["ctStores"]]))
        dump = lambda n: f"vzdump {n} --storage local --mode snapshot --compress zstd --remove 0 --notes-template '{{{{guestname}}}}'"  # noqa: E731
        for ad, is_, kw, komut in (("VM yedeği; eski yedekler silinmez", "yedekal", {"konuk": "vm 101 eski", "depo": "local"}, [dump(101)]), ("CT yedeği", "yedekal", {"konuk": "ct 102 dns", "depo": "local"}, [dump(102)]),
                                   ("numarası dolu: yeni numara, yeni MAC, yeni ad", "yedekac", {"yedek": Y101, "depo": "local-lvm"}, [f"qmrestore {Y101} 105 --storage local-lvm --unique 1", "qm set 105 --name eski-105"]),
                                   ("numarası boş: aynı numara ve MAC", "yedekac", {"yedek": Y777, "depo": "local-lvm"}, [f"pct restore 777 {Y777} --storage local-lvm"]),
                                   ("PBS yedeği", "yedekac", {"yedek": PBS, "depo": "local-lvm"}, [f"qmrestore {PBS} 105 --storage local-lvm --unique 1", "qm set 105 --name eski-105"]),
                                   ("silme", "yedeksil", {"yedek": Y101}, [f"pvesm free {Y101}"])):
            setup()
            rc, out, err = run(is_, **kw)
            check(ad, (0, komut), (rc, degistirdi()) if rc == 0 else (rc, err))

        for koru, vol in (("1", Y101), ("0", Y102)):
            setup()
            check("koruma " + koru, (0, [f"pvesh set /nodes/pve/storage/local/content/{vol} --protected {koru}"], koru == "1"), (lambda rc: (rc, degistirdi(), next(y["protected"] for y in json.loads(run("oku")[1])["backups"] if y["vol"] == vol)))(run("yedekkoru", yedek=vol, ayar="koru=" + koru)[0]))
        for vol, metin in ((Y101, ""), (Y101, "koru=2"), ("local:backup/yok", "koru=1"), ("", "koru=1")):
            setup()
            check(f"koruma reddi: {vol!r} {metin!r}", (1, []), (run("yedekkoru", yedek=vol, ayar=metin)[0], degistirdi()))

        def kapali(**kw):
            setup(**kw)
            s = state()
            s["vm"]["101"]["status"] = "stopped"
            s["ct"]["102"]["rootfs"] = "baska-lvm:vm-102-disk-0,size=8G"
            degis(**s)

        kapali(yanit={"qmrestore " + Y101: "backup belongs to another guest: its uid 'a' differs from uid 'b' of the existing VM 101 - use 'allow-identity-mismatch' to overwrite the VM anyway"})
        check("aynı numaralı başka makinenin yedeği: Proxmox'un reddi anlaşılır", (1, True), (lambda x: (x[0], "başka bir makinenin" in x[2] and "ayrı olarak geri yükleyin" in x[2]))(run("yedekyaz", konuk="vm 101 eski", yedek=Y101)))
        kapali(yanit={"vzdump 101": "400 Parameter verification failed.\nstorage: storage 'x' is not available\nmode: bad value\nvzdump {<vmid>} [OPTIONS]"})
        check("parametre hatasında neden görünür, kullanım satırı değil", (1, True, False), (lambda x: (x[0], "storage: storage 'x' is not available; mode: bad value" in x[2], "OPTIONS" in x[2]))(run("yedekal", konuk="vm 101 eski", depo="local")))
        kapali()
        check("VM'in üstüne", (0, [f"qmrestore {Y101} 101 --force 1"]), (run("yedekyaz", konuk="vm 101 eski", yedek=Y101)[0], degistirdi()))
        kapali()
        check("CT'nin üstüne: kendi deposunda", (0, [f"pct restore 102 {Y102} --force 1 --storage baska-lvm"]), (run("yedekyaz", konuk="ct 102 dns", yedek=Y102)[0], degistirdi()))
        yok = "local:backup/vzdump-qemu-101-2020_01_01-00_00_00.vma.zst"
        for ad, hazirla, is_, kw, kotu in (("yedek tutmayan depo", setup, "yedekal", {"konuk": "vm 101 eski", "depo": "local-lvm"}, "yedek tutmuyor"), ("etkin olmayan depo", setup, "yedekal", {"konuk": "vm 101 eski", "depo": "nfs"}, "etkin değil"), ("seçenek gibi depo", setup, "yedekal", {"konuk": "vm 101 eski", "depo": "--all"}, "etkin değil"),
                                           ("adı değişen konuk", setup, "yedekal", {"konuk": "vm 101 yeni", "depo": "local"}, "adı artık"), ("olmayan yedek", setup, "yedekac", {"yedek": yok, "depo": "local-lvm"}, "bulunamadı"), ("kötü yol", setup, "yedekac", {"yedek": "local:backup/../x.vma.zst", "depo": "local-lvm"}, "bulunamadı"),
                                           ("VM diski tutmayan depo", setup, "yedekac", {"yedek": Y101, "depo": "local"}, "VM diski"), ("CT diski tutmayan depo", setup, "yedekac", {"yedek": Y777, "depo": "local"}, "CT diski"),
                                           ("açık konuğun üstüne", setup, "yedekyaz", {"konuk": "vm 101 eski", "yedek": Y101}, "Önce kapatın"), ("başka konuğun yedeği", kapali, "yedekyaz", {"konuk": "vm 101 eski", "yedek": Y102}, "konuğunun değil"), ("silinecek yedek yok", setup, "yedeksil", {"yedek": ""}, "bulunamadı"), ("korumalı yedek", setup, "yedeksil", {"yedek": Y102}, "korumalı")):
            hazirla()
            rc, out, err = run(is_, **kw)
            check(f"yedek reddi: {ad}", (1, True, []), (rc, kotu in err and "Traceback" not in err, degistirdi()) if kotu in err else (rc, err))
        for mp in ("/srv/veri,mp=/veri", "local-lvm:vm-102-disk-1,mp=/veri,size=8G"):
            kapali()
            s = state()
            s["ct"]["102"]["mp0"] = mp
            degis(**s)
            check(f"ek diski olan CT'nin üstüne yazılmaz: {mp[:9]}", (1, True, []), (lambda x: (x[0], "ek diski" in x[2], degistirdi()))(run("yedekyaz", konuk="ct 102 dns", yedek=Y102)))
        setup(dump="INFO: starting\nERROR: Backup of VM 101 failed - no space left on device\nINFO: Failed at 2027\njob errors\n")
        check("yedeğin asıl nedeni görünür", (1, True), (lambda x: (x[0], x[2].strip().endswith("no space left on device")))(run("yedekal", konuk="vm 101 eski", depo="local")))
        setup()
        run("kur")
        check("kurulumu bitmemiş VM yedeklenmez", (1, False), (run("yedekal", depo="local")[0], "vzdump" in calls()))

    if KISIM in ("", "container"):
        print("-- container açma")
        setup()
        o = json.loads(run("oku")[1])
        check("şablonlar: yalnız Debian 12+ ve Ubuntu, amd64; inmiş olan işaretli", [(UBU, True), (DEB, False)], [(t["name"], t["ready"]) for t in o["templates"]])
        setup(liste=None)
        check("Proxmox'un listesi okunamazsa depodakiler kalır", [UBU], [t["name"] for t in json.loads(run("oku")[1])["templates"]])
        setup()
        rc, out, err = run("ctdenetle", istek=CT)
        check("container denetimi yalnız gösterir", (0, True, []), (rc, "512 MB" in out and "indirilecek" not in out, degistirdi()))
        rc, out, err = run("ctkur", istek=CT)
        c = state()["ct"].get("105", {})
        check("container açılır, başlar, hazır işaretlenir", (0, "running", "dns2", "keylab-ct", "1", "nesting=1", "local-lvm:8", "name=eth0,bridge=vmbr0,ip=dhcp", "local:vztmpl/" + UBU, True),
              (rc, c.get("status"), c.get("name"), c.get("tags"), c.get("unprivileged"), c.get("features"), c.get("rootfs"), c.get("net0"), c.get("kaynak"), c.get("description", "").endswith(" hazir=1")) if rc == 0 else (rc, out, err))
        betik = (b / "betik").read_text()
        check("container: parola yalnız openssl'de, özeti yalnız stdin'de", (False, False, False, True), (PAROLA in calls() + out + err, OZET in calls() + out + err, PAROLA in betik, "'ayse:" + OZET + "'" in betik))
        check("container betiği: anahtar, parolasız SSH, root kapalı, yer tutucu kalmaz", (True, True, True, False), ("'" + PUB + "'" in betik, "PasswordAuthentication no" in betik, "PermitRootLogin no" in betik, bool(re.search(r"@[KOA]@", betik))))
        check("container betiği geçerli bash", (0, ""), (lambda x: (x.returncode, x.stderr))(subprocess.run(["/bin/bash", "-n"], input=betik, capture_output=True, text=True)))
        g = [g for g in json.loads(run("oku")[1])["guests"] if g["id"] == "105"][0]
        check("container kartı", (True, "ready", "ayse", "192.0.2.8", ["ssh_password", "services"], ["ok", "ok"], True), (g["mine"], g["stage"], g["user"], g["ip"], [k["id"] for k in g["checks"]], [k["result"] for k in g["checks"]], g["hostKey"].startswith("SHA256:")))
        (b / "cagri").write_text("")
        check("açık container silinmez", (1, []), (run("sil", konuk="ct 105 dns2")[0], degistirdi()))
        s = state()
        s["ct"]["105"]["status"] = "stopped"
        degis(**s)
        check("kapalı container silinir", (0, ["pct destroy 105 --purge 1"]), (run("sil", konuk="ct 105 dns2")[0], degistirdi()))
        check("KeyLab'ın açmadığı container silinmez", (1, True), (lambda x: (x[0], "KeyLab'dan açılmadı" in x[2]))(run("sil", konuk="ct 102 dns")))
        setup()
        rc, out, err = run("ctkur", istek=CT.replace(UBU, DEB))
        check("inmemiş şablon önce indirilir", (0, "pveam download local " + DEB, "local:vztmpl/" + DEB), (rc, degistirdi()[0], state()["ct"]["105"]["kaynak"]) if rc == 0 else (rc, out, err))
        for ad, bozuk, aranan, kalan in (("indirme", "pveam", "indirilemedi", False), ("açma", "pct create", "açılamadı", False), ("başlatma", "pct start", "yarım kaldı", True), ("kurulum", "pct exec", "yarım kaldı", True), ("işaretleme", "pct set", "yarım kaldı", True)):
            setup(bozuk=[bozuk])
            rc, out, err = run("ctkur", istek=CT.replace(UBU, DEB))
            check(f"{ad} düşerse", (1, True, kalan, False), (rc, aranan in err, "105" in state()["ct"], "Traceback" in err or OZET in err))
            if kalan:
                degis(bozuk=[])
                check(f"{ad} düşerse kart yarım der", ["broken"], [g["stage"] for g in json.loads(run("oku")[1])["guests"] if g["id"] == "105"])
        for ad, kw, aranan in (("dolu numara", {"istek": CT.replace("no=105", "no=102")}, "numarası dolu"), ("var olan ad", {"istek": CT.replace("ad=dns2", "ad=eski")}, "zaten var"), ("yanlış depo", {"istek": CT.replace("depo=local-lvm", "depo=local")}, "container diski tutamıyor"),
                               ("bilinmeyen şablon", {"istek": CT.replace(UBU, "debian-11-standard_11.7-1_amd64.tar.zst")}, "şablonu bulunamadı"), ("ağ", {"istek": CT.replace("vmbr0", "vmbr9")}, "köprüsü yok"), ("çekirdek", {"istek": CT.replace("cekirdek=1", "cekirdek=5")}, "4 işlemci"),
                               ("bellek", {"istek": CT.replace("bellek=512", "bellek=65536")}, "15 GB"), ("az bellek", {"istek": CT.replace("bellek=512", "bellek=32")}, "en az 64"), ("root", {"istek": CT.replace("ayse", "root")}, "kullanılamaz"), ("eksik alan", {"istek": CT.replace(" ag=vmbr0", "")}, "eksik alan"),
                               ("fazla alan", {"istek": CT + " iso=x"}, "anlaşılamadı"), ("özel anahtar", {"anahtar": "-----BEGIN"}, "anahtarı geçersiz"), ("kısa parola", {"parola": "kisa"}, "en az 12")):
            setup()
            rc, out, err = run("ctkur", **{"istek": CT, **kw})
            check(f"container reddi: {ad}", (1, True, []), (rc, aranan in err, degistirdi()) if aranan in err else (rc, err))
        SABIT = CT + " ip=192.0.2.50/24 gw=192.0.2.1"
        setup(ag=["vmbr0", "vmbr1"])
        check("köprülerin ağı okunur", [{"name": "vmbr0", "cidr": "192.0.2.5/24", "gateway": "192.0.2.1"}, {"name": "vmbr1", "cidr": "", "gateway": ""}], json.loads(run("oku")[1])["networks"])
        setup()
        rc, out, err = run("ctkur", istek=SABIT)
        check("sabit IP'li container", (0, "name=eth0,bridge=vmbr0,ip=192.0.2.50/24,gw=192.0.2.1", True), (rc, state()["ct"]["105"]["net0"], "ping -n -c 2 -W 1 192.0.2.50" in calls()) if rc == 0 else (rc, err))
        (b / "etc/pve/lxc/150.conf").write_text("net0: name=eth0,bridge=vmbr0,gw=192.0.2.1,ip=192.0.2.60/24,type=veth\n\n[eski]\nnet0: name=eth0,ip=192.0.2.61/24\n")
        for ip, gw, aranan in (("192.0.2.50", "192.0.2.1", "biçiminde"), ("192.0.2.256/24", "192.0.2.1", "biçiminde"), ("dhcp", "192.0.2.1", "biçiminde"), ("192.0.2.50/24,hwaddr=x", "192.0.2.1", "biçiminde"), ("192.0.2.50/24", "x", "biçiminde"), ("::1/64", "192.0.2.1", "biçiminde"), ("192.0.2.0/24", "192.0.2.1", "verilebilecek"),
                               ("192.0.2.255/24", "192.0.2.1", "verilebilecek"), ("192.0.2.50/32", "192.0.2.1", "verilebilecek"), ("127.0.0.5/8", "127.0.0.1", "verilebilecek"), ("192.0.2.50/24", "198.51.100.1", "Ağ geçidi"), ("192.0.2.50/24", "192.0.2.50", "Ağ geçidi"), ("192.0.2.60/24", "192.0.2.1", "150 numaralı"), ("192.0.2.70/24", "192.0.2.1", "başka bir cihaz")):
            setup(dolu=["192.0.2.70"])
            rc, out, err = run("ctkur", istek=f"{CT} ip={ip} gw={gw}")
            check(f"sabit IP reddi: {ip} {gw}", (1, True, []), (rc, aranan in err and "Traceback" not in err, degistirdi()) if aranan in err else (rc, err))
        setup()
        (b / "bin/ping").rename(b / "bin/ping.yok")
        check("ping yoksa uyarır, durmaz", (0, True), (lambda x: (x[0], "denetlenemedi" in x[1]))(run("ctdenetle", istek=SABIT)) if not any(os.path.exists(f"{d}/ping") for d in ("/usr/bin", "/bin")) else (0, True))
        (b / "bin/ping.yok").rename(b / "bin/ping")
        setup()
        check("yalnız snapshot'ta geçen ve benzer adres engel değildir", [0, 0], [run("ctdenetle", istek=f"{CT} ip={x}/24 gw=192.0.2.1")[0] for x in ("192.0.2.61", "192.0.2.6")])
        check("geçitsiz sabit IP", (1, True), (lambda x: (x[0], "eksik alan" in x[2]))(run("ctdenetle", istek=CT + " ip=192.0.2.50/24")))
        (b / "etc/pve/lxc/150.conf").unlink()
        setup(depo=[{"storage": "local-lvm", "active": 1, "content": "images,rootdir", "avail": 200 * GIB, "total": 300 * GIB}], sablon=[])
        check("şablon indirecek depo yoksa söylenir", (1, True, []), (lambda x: (x[0], "Container template" in x[2], degistirdi()))(run("ctkur", istek=CT)))
        setup()
        (b / "dev/kvm").unlink()
        check("container KVM istemez", 0, run("ctdenetle", istek=CT)[0])

    if KISIM in ("", "degistirme"):
        print("-- boyut")

        def boy(metin, k="vm 101 eski", acik=True, **x):
            setup()
            s = state()
            s["vm"]["101"].update({"scsi0": "local-lvm:vm-101-disk-1,iothread=1,size=80G", "ide2": "none,media=cdrom", "efidisk0": "local-lvm:vm-101-disk-0,size=4M", "boot": "order=scsi0;ide2"})
            s["ct"]["102"].update({"rootfs": "local-lvm:vm-102-disk-0,size=3584M"})
            s["vm" if k.startswith("vm") else "ct"][k.split()[1]].update({"status": "running" if acik else "stopped", **x})
            degis(**s)
            rc, out, err = run("boyut", konuk=k, boyut=metin)
            return rc, degistirdi(), out + err

        for ad, kw, komut in (("hepsi", {"metin": "cekirdek=4 bellek=8192 disk=100"}, ["qm set 101 --cores 4 --memory 8192", "qm resize 101 scsi0 100G"]), ("yalnız disk", {"metin": "disk=81"}, ["qm resize 101 scsi0 81G"]), ("yalnız bellek", {"metin": "bellek=512"}, ["qm set 101 --memory 512"]),
                              ("iki soket", {"metin": "cekirdek=4", "sockets": 2}, ["qm set 101 --cores 2"]), ("eski açılış diski", {"metin": "disk=10", "boot": "c", "bootdisk": "virtio0", "virtio0": "x:y,size=9G"}, ["qm resize 101 virtio0 10G"]),
                              ("CT", {"metin": "cekirdek=1 bellek=2048 disk=4", "k": "ct 102 dns"}, ["pct set 102 --cores 1 --memory 2048", "pct resize 102 rootfs 4G"]), ("kapalı CT'de az bellek", {"metin": "bellek=512", "k": "ct 102 dns", "acik": False}, ["pct set 102 --memory 512"])):
            r = boy(**kw)
            check("boyut: " + ad, (0, komut), r[:2] if r[0] == 0 else r)
        for metin, kw, kotu in (("", {}, "yazılmadı"), ("disk=80", {}, "yalnız büyütülebilir; şimdi 80 GB"), ("disk=3", {"k": "ct 102 dns"}, "şimdi 3.5 GB"), ("cekirdek=5", {}, "4 işlemci"), ("bellek=65536", {}, "15 GB"), ("bellek=32", {}, "en az 64"), ("bellek=1024", {"k": "ct 102 dns"}, "1024 MB kullanıyor"),
                                ("cekirdek=3", {"sockets": 2}, "katı olmalı"), ("cekirdek=2", {"vcpus": 1}, "işlemci sınırı"), ("cekirdek=2", {"k": "ct 102 dns", "cpulimit": "1"}, "işlemci sınırı"), ("disk=0", {}, "anlaşılamadı"), ("disk=+5", {}, "anlaşılamadı"), ("disk=90 disk=91", {}, "anlaşılamadı"), ("x=1", {}, "anlaşılamadı"), ("bellek=1e3", {}, "anlaşılamadı"),
                                ("cekirdek=2 disk=10", {}, "yalnız büyütülebilir"), ("disk=90", {"boot": "", "virtio0": "x:y,size=9G"}, "disk bulunamadı"), ("disk=90", {"k": "vm 101 yeni"}, "adı artık")):
            r = boy(metin, **kw)
            check(f"boyut reddi: {metin!r} {kw}", (1, [], True), (*r[:2], kotu in r[2] and "Traceback" not in r[2]) if kotu in r[2] else r)
        setup()
        run("kur")
        check("kurulumu bitmemiş VM'in boyutu değişmez", (1, True), (lambda x: (x[0], "kurulumu tamamlayın" in x[2]))(run("boyut", boyut="cekirdek=1")))
        def ic(metin, tur="docker", duzen="lvm", vmx=None, **kw):
            x = {"lsblk": diskli(100, 77)}
            kurulu(x, {"status": "running", "scsi0": "local-lvm:vm-105-disk-1,size=80G", "boot": "order=scsi0;ide2", "ide3": "none,media=cdrom", **(vmx or {})}, buyumus=diskli(100, 97, **({"/var": 55} if tur == "docker" else {"/": 40})), **kw)
            s = state()
            s["vm"]["105"]["description"] = s["vm"]["105"]["description"].replace("tur=docker", "tur=" + tur).replace("duzen=lvm", "duzen=" + duzen)
            degis(**s)
            rc, out, err = run("boyut", boyut=metin)
            c = [x for x in calls().splitlines() if "/bin/sh" in x or x.startswith("qm guest exec") and "growpart" in x]
            return rc, out + err, calls(), bool(c)

        def kart():
            return [(g["unused"], [k["result"] for k in g["checks"]][:1]) for g in json.loads(run("oku")[1])["guests"] if g["id"] == "105"]
        rc, ekran, cg, ic_ = ic("disk=100")
        check("disk büyüyünce /var da büyür, kayıt yenilenir", (0, True, True, True, [(0, ["ok"])]), (rc, "/var büyüdü, şimdi 55 GB" in ekran, cg.rstrip().endswith("sh lvm sistem var") or " sh lvm sistem var" in cg, "var=55" in state()["vm"]["105"]["description"], kart()) if rc == 0 else (rc, ekran))
        check("kayıttaki öbür bölümler ve anahtar değişmez", True, all(x in state()["vm"]["105"]["description"] for x in ("root=20", "log=5", "anahtar=SHA256:", "tur=docker")))
        rc, ekran, cg, ic_ = ic("disk=100", tur="sunucu")
        check("normal sunucuda / büyür", (0, True, True), (rc, " sh lvm sistem root" in cg, "root=40" in state()["vm"]["105"]["description"]))
        rc, ekran, cg, ic_ = ic("disk=100", duzen="tek")
        check("tek bölümde / büyür, kayda dokunulmaz", (0, True, False), (rc, " sh tek /" in cg, "--description" in cg))
        rc, ekran, cg, ic_ = ic("disk=100", buyumez=True)
        check("bölüm büyümezse disk büyümüş sayılır, neden yazılır, okuma sürer", (0, True, [(20, ["ok"])]), (rc, "UYARI: VM'in içindeki bölüm büyütülemedi: FAILED: kotu" in ekran, kart()))
        rc, ekran, cg, ic_ = ic("bolum", buyumez=True)
        check("Bölümü büyüt düşerse hata verir", (1, True), (rc, "FAILED: kotu" in ekran and "Traceback" not in ekran))
        rc, ekran, cg, ic_ = ic("bolum")
        check("Bölümü büyüt diske dokunmaz", (0, True, False), (rc, ic_, "qm resize" in cg))
        rc, ekran, cg, ic_ = ic("disk=100", vmx={"status": "stopped"})
        check("kapalı VM'de yalnız disk büyür, sonrası söylenir", (0, True, False, True), (rc, "qm resize 105 scsi0 100G" in cg, ic_, "Bölümü büyüt" in ekran))
        check("kapalı VM'de Bölümü büyüt", (1, True, False), (lambda x: (x[0], "kapalı ya da yanıt" in x[1], x[3]))(ic("bolum", vmx={"status": "stopped"})))
        check("işlemci değişince bölüme dokunulmaz", (0, False), (lambda x: (x[0], x[3]))(ic("cekirdek=1")))
        setup()
        for k in ("vm 101 eski", "ct 102 dns"):
            check(f"KeyLab'ın kurmadığında Bölümü büyüt yok: {k}", (1, []), (run("boyut", boyut="bolum", konuk=k)[0], degistirdi()))
        check("betik geçerli sh", (0, ""), (lambda x: (x.returncode, x.stderr))(subprocess.run(["/bin/sh", "-n"], input=re.search(r'BUYUT = r"""(.*?)"""', SCRIPT, re.S).group(1), capture_output=True, text=True)))
        setup()
        check("bekleyen değişiklik görünür", [("101", True), ("102", False)], [(g["id"], g["pending"]) for g in json.loads(run("oku")[1])["guests"]])
        eski102 = oku_dosya102.read_text() if (oku_dosya102 := b / "etc/pve/lxc/102.conf").exists() else None
        for metin, bekle in (("cores: 2\n\n[pve:pending]\nmeta: uid=abc\n", False), ("cores: 2\n\n[pve:pending]\nmeta: uid=abc\ncores: 4\n", True), ("cores: 2\n\n[pve:pending]\n\n[ilk]\ncores: 1\n", False)):
            oku_dosya102.write_text(metin)
            check(f"bekleyen ayar: {metin!r}", bekle, next(g["pending"] for g in json.loads(run("oku")[1])["guests"] if g["id"] == "102"))
        oku_dosya102.write_text(eski102) if eski102 is not None else oku_dosya102.unlink()

        print("-- silme")
        kurulu()
        (b / "iso/baska.iso").write_text("x")
        rc, out, err = run("sil")
        check("kapalı VM ve ayar ISO'su silinir, başkası kalır", (0, ["101", "900"], ["baska.iso"], True), (rc, sorted(state()["vm"]), [f.name for f in (b / "iso").iterdir()], "qm destroy 105 --purge 1" in calls()))
        for ad, k, hazirla, kotu in (("KeyLab'ın açmadığı", "vm 101 eski", None, "buradan silinmez"), ("CT", "ct 102 dns", None, "buradan silinmez"), ("adı değişen", "vm 105 eski", None, "adı artık"), ("açık", "vm 105 web1", "running", "açık"), ("olmayan", "vm 107 x", None, "konuk yok")):
            kurulu(vmx={"status": hazirla or "stopped"})
            rc, out, err = run("sil", konuk=k)
            check(f"silme reddi: {ad}", (1, True, False, True), (rc, kotu in err, "destroy" in calls(), (b / "iso/keylab-ayar-105.iso").exists()))
        kurulu(bozuk=[])
        degis(bozuk=["qm destroy"])
        rc, out, err = run("sil")
        check("silinemeyen VM'in ayar ISO'su yerinde kalır", (1, True, True), (rc, "bozuldu" in err, (b / "iso/keylab-ayar-105.iso").exists()))
        os.rename(b / "etc/pve", b / "etc/yok")
        setup_disi = run("oku")
        os.rename(b / "etc/yok", b / "etc/pve")
        check("Proxmox değilse durur", (1, True), (setup_disi[0], "Proxmox değil" in setup_disi[2]))

        gorev = next(t for t in lib.load("roles/proxmox_motor/tasks/main.yml") if "ansible.builtin.command" in t)
        check("istek sunucunun günlüğüne de yazılmaz (no_log)", True, gorev.get("no_log"))

    if KISIM in ("", "gunluk"):
        Q101, L102 = b / "etc/pve/qemu-server/101.conf", b / "etc/pve/lxc/102.conf"
        eski101, eski102 = Q101.read_text(), L102.read_text()
        son = lambda: [c for c in degistirdi() if " " in c]  # noqa: E731
        ISTEK_VM, ISTEK_CT = {"konuk": "vm 101 eski"}, {"konuk": "ct 102 dns"}

        def dene(is_, **kw):
            rc, out, err = run(is_, **kw)
            return rc, out + err, son()

        def red(ad, is_, aranan, **kw):
            rc, ekran, c = dene(is_, **kw)
            check("red: " + ad, (1, True, []), (rc, aranan in ekran and "Traceback" not in ekran, c) if aranan in ekran else (rc, ekran[-300:]))

        print("-- okunan ayarlar, grafik, zamanlama")
        NET, VMCONF = "name=eth0,bridge=vmbr0,hwaddr=BC:24:11:00:00:01,ip=192.0.2.60/24,gw=192.0.2.1,type=veth", "#onboot: 1\nboot: order=scsi0\nonboot: 1\nide2: local:iso/debian-13.iso,media=cdrom,size=3G\nscsi0: local-lvm:vm-101-disk-0,size=80G\nscsi1: local-lvm:vm-101-disk-1,size=500G\nnet0: virtio=AA,bridge=vmbr0\n\n[ilk]\nonboot: 0\nscsi2: x:y,size=1G\n"
        Q101.write_text(VMCONF)
        L102.write_text(f"net0: {NET}\nrootfs: local-lvm:x,size=8G\nmp0: local-lvm:y,mp=/mnt/veri,size=20G\n")
        setup(rrd=[{"time": 1800 * 50, "cpu": 0.5, "mem": 1, "maxmem": 4}, {"time": 1800 * 50 - 60, "cpu": 0.3, "mem": 1, "maxmem": 4}, {"time": 1800 * 49, "memused": 3, "memtotal": 4}, {"time": 1800 * 47}, {"time": 1, "cpu": 1}])
        o = json.loads(run("oku")[1])
        v, c = o["guests"]
        check("VM ayarları", (True, "local:iso/debian-13.iso", [{"name": "scsi1", "size": 500, "path": "", "store": "local-lvm"}], ""), (v["onboot"], v["cd"], v["disks"], v["net"]))
        check("container ayarları", (False, "192.0.2.60/24", "192.0.2.1", "vmbr0", [{"name": "mp0", "size": 20, "path": "/mnt/veri", "store": "local-lvm"}], ""), (c["onboot"], c["net"], c["gateway"], c["bridge"], c["disks"], c["cd"]))
        check("grafik: 48 dilim, ortalama, boşluk -1", (48, [-1, 40], [75, 25], True, False), (len(o["series"]["cpu"]), o["series"]["cpu"][-2:], o["series"]["memory"][-2:], v["series"] == o["series"], "series" in c))
        check("sorunlu görevin son satırları", [("qmstart", 0), ("vzdump", 15)], [(g["type"], len(g["log"])) for g in o["tasks"]])
        check("görevin kimliği dışarı yazılmaz", False, "UPID" in json.dumps(o))
        check("takılabilen ISO'lar", 3, len(o["cds"]))
        check("zamanlama okunur", [{"id": "backup-1", "on": False, "when": "sun 01:00", "store": "local", "guests": [], "all": True, "keep": 3, "next": 99}], o["schedules"])
        setup(iso=["local:iso/keylab-ayar-105.iso"], durumsuz=True)
        o = json.loads(run("oku")[1])
        check("ayar ISO'su listelenmez; grafik alınamazsa okuma sürer", ([], [], 2), (o["cds"], o["series"]["cpu"], len(o["guests"])))

        print("-- ayarlar")
        yaz = lambda **kw: [setup(**kw), degis(vm={**state()["vm"], "101": {**state()["vm"]["101"], "ide2": "none,media=cdrom", "scsi0": "local-lvm:x,size=80G"}}, ct={"102": {**state()["ct"]["102"], "net0": NET, "rootfs": "local-lvm:x,size=8G"}})]  # noqa: E731
        for ad, hedef, metin, bekle in (("açılışta başlat", ISTEK_VM, "acilis=1", "qm set 101 --onboot 1"), ("container'da kapat", ISTEK_CT, "acilis=0", "pct set 102 --onboot 0"), ("ISO tak", ISTEK_VM, "iso=local:iso/debian-13.iso", "qm set 101 --ide2 local:iso/debian-13.iso,media=cdrom"),
                                        ("DHCP'ye geç", ISTEK_CT, "ip=dhcp", "pct set 102 --net0 " + NET.replace("ip=192.0.2.60/24,gw=192.0.2.1,", "") + ",ip=dhcp"),
                                        ("sabit IP", ISTEK_CT, "ip=192.0.2.61/24 gw=192.0.2.1", "pct set 102 --net0 " + NET.replace("ip=192.0.2.60/24,gw=192.0.2.1,", "") + ",ip=192.0.2.61/24,gw=192.0.2.1")):
            yaz()
            check(ad, (0, [bekle]), (lambda x: (x[0], x[2]) if x[0] == 0 else x)(dene("ayarla", ayar=metin, **hedef)))
        yaz(dolu=["192.0.2.60"])
        check("kendi adresi dolu sayılmaz", 0, dene("ayarla", ayar="ip=192.0.2.60/25 gw=192.0.2.1", **ISTEK_CT)[0])
        yaz()
        degis(vm={"101": {**state()["vm"]["101"], "ide2": "local:iso/x.iso,media=cdrom", "sata1": "nas:iso/y.iso,media=cdrom"}})
        check("bütün ISO'lar çıkar", ["qm set 101 --ide2 none,media=cdrom --sata1 none,media=cdrom"], dene("ayarla", ayar="iso=yok", **ISTEK_VM)[2])
        for ad, hedef, metin, aranan in (("boş istek", ISTEK_VM, "", "Değişecek"), ("bilinmeyen alan", ISTEK_VM, "args=-x", "anlaşılamadı"), ("yinelenen", ISTEK_VM, "acilis=1 acilis=0", "anlaşılamadı"), ("bozuk açılış", ISTEK_VM, "acilis=2", "anlaşılamadı"), ("VM'de adres", ISTEK_VM, "ip=dhcp", "yalnız container"),
                                         ("geçitsiz", ISTEK_CT, "ip=192.0.2.61/24", "birlikte"), ("DHCP'de geçit", ISTEK_CT, "ip=dhcp gw=192.0.2.1", "birlikte"), ("adressiz geçit", ISTEK_CT, "gw=192.0.2.1", "Sabit IP"), ("adreste seçenek", ISTEK_CT, "ip=192.0.2.61/24,hwaddr=x gw=192.0.2.1", "biçiminde"),
                                         ("container'da ISO", ISTEK_CT, "iso=yok", "yalnız VM"), ("olmayan ISO", ISTEK_VM, "iso=local:iso/yok.iso", "bulunamadı"), ("takılı olmayanı çıkarma", ISTEK_VM, "iso=yok", "takılı ISO yok"), ("ad değişmiş", {"konuk": "vm 101 baska"}, "acilis=1", "")):
            yaz()
            red(ad, "ayarla", aranan, ayar=metin, **hedef)
        yaz(dolu=["192.0.2.70"])
        red("dolu adres", "ayarla", "başka bir cihaz", ayar="ip=192.0.2.70/24 gw=192.0.2.1", **ISTEK_CT)

        print("-- açılış sırası ve açıklama")
        b64 = lambda x: base64.urlsafe_b64encode(x.encode()).decode().rstrip("=")  # noqa: E731
        KAYIT_, NOTU = "keylab kullanici=ayse tur=docker var=35 hazir=1", "Ev sunucusu: çay=2\nikinci satır"

        def ayarli(tur="vm", **ek):
            yaz()
            no = {"vm": "101", "ct": "102"}[tur]
            degis(**{tur: {**state()[tur], no: {**state()[tur][no], **ek}}})
        for ad, tur, ek, metin, bekle in (("sıra yazılır", "vm", {}, "sira=2 bekle=30", "qm set 101 --startup order=2,up=30"), ("yazılmayan korunur, eski biçim okunur", "ct", {"startup": "3,down=60"}, "bekle=5", "pct set 102 --startup order=3,up=5,down=60"), ("tek alan silinir", "vm", {"startup": "order=3,up=9"}, "bekle=yok", "qm set 101 --startup order=3"),
                                          ("hepsi silinir", "vm", {"startup": "order=3"}, "sira=yok", "qm set 101 --delete startup"), ("sıfır geçerlidir", "vm", {}, "sira=0", "qm set 101 --startup order=0"), ("açıklama yazılır", "vm", {}, "not=" + b64("kisa"), "qm set 101 --description kisa"), ("açıklama silinir", "vm", {"description": "eski"}, "not=-", "qm set 101 --delete description"),
                                          ("ikisi birden silinir", "vm", {"description": "eski", "startup": "order=1"}, "sira=yok not=-", "qm set 101 --delete startup,description")):
            ayarli(tur, **ek)
            check("sıra/açıklama: " + ad, (0, [bekle]), (lambda x: (x[0], x[2]) if x[0] == 0 else x)(dene("ayarla", ayar=metin, **(ISTEK_VM if tur == "vm" else ISTEK_CT))))
        ayarli()
        check("olmayanı silmek Proxmox'a gitmez", (0, []), (lambda x: (x[0], x[2]))(dene("ayarla", ayar="sira=yok not=-", **ISTEK_VM)))
        for metin, kalan_ in (("not=" + b64(NOTU), KAYIT_ + "\n\n" + NOTU), ("not=-", KAYIT_)):
            ayarli("ct", tags="keylab-ct", description="üste yazılan\n" + KAYIT_ + "\n\neski not")
            check("KeyLab'ın kaydı korunur: " + metin[:5], (0, kalan_), (lambda x: (x[0], state()["ct"]["102"]["description"]))(dene("ayarla", ayar=metin, **ISTEK_CT)))
        ayarli("vm", tags="keylab-vm", description="hazir=1")
        red("kaydı okunamayan KeyLab konuğu", "ayarla", "kurulum kaydı okunamadı", ayar="not=" + b64("x"), **ISTEK_VM)
        for ad, metin, aranan in (("harfli sıra", "sira=a", "3600"), ("uzun süre", "bekle=9999", "3600"), ("eksi", "sira=-1", "3600"), ("bozuk base64", "not=%%", "anlaşılamadı"), ("UTF-8 değil", "not=_w", "anlaşılamadı"), ("uzun açıklama", "not=" + b64("ç" * 301), "çok uzun"), ("denetim karakteri", "not=" + b64("a\x1bb"), "kullanılamayan"), ("sahte kayıt", "not=" + b64("x\nkeylab kullanici=root"), "kullanılamayan")):
            ayarli()
            red("açıklama: " + ad, "ayarla", aranan, ayar=metin, **ISTEK_VM)
        Q101.write_text("#keylab kullanici=ayse hazir=1\n#\n#%C3%A7ay%3A 2\n#<b>x\nstartup: order=2,up=30\n\n[ilk]\n#eski\nstartup: order=9\n")
        setup()
        check("okuma: sıra ve açıklama", [({"order": 2, "up": 30, "down": -1}, "çay: 2\n<b>x")], [(g["startup"], g["note"]) for g in json.loads(run("oku")[1])["guests"] if g["id"] == "101"])

        print("-- toplu güç")
        COK = {"vm": {"101": {"status": "running", "name": "eski"}, "103": {"status": "stopped", "name": "kapali"}, "104": {"status": "running", "name": "yonlendirici"}}, "ct": {"102": {"status": "stopped", "name": "dns"}}}
        hal = lambda: {n: v["status"][0] for k in ("vm", "ct") for n, v in state()[k].items() if not v.get("template")}  # noqa: E731
        for ad, kw, guc_, sec, bekle in (("başlatma yalnız kapalı seçilenleri açar", {}, "start", "101:eski,102:dns", (0, {"101": "r", "102": "r", "103": "s", "104": "r"}, "Başlatıldı: dns (102).", True)), ("kapatma yalnız seçilenleri kapatır", {}, "shutdown", "101:eski,103:kapali", (0, {"101": "s", "102": "s", "103": "s", "104": "r"}, "Kapatıldı: eski (101).", True)),
                                         ("kapanmayan bildirilir", {"kapanmaz": ["104"]}, "shutdown", "101:eski,104:yonlendirici", (3, {"101": "s", "102": "s", "103": "s", "104": "r"}, "kapanmayan: yonlendirici (104). Kapatıldı: eski (101).", True)), ("açılmayan bildirilir", {"acilmaz": ["102"]}, "start", "102:dns,103:kapali", (3, {"101": "r", "102": "s", "103": "r", "104": "r"}, "açılmayan: dns (102). Başlatıldı: kapali (103).", True)),
                                         ("hepsi zaten açıksa dokunulmaz", {}, "start", "101:eski", (0, {"101": "r", "102": "s", "103": "s", "104": "r"}, "zaten açık", False))):
            setup(**COK, **kw)
            x = dene("guctoplu", guc=guc_, ayar="konuk=" + sec)
            check("toplu: " + ad, bekle, (x[0], hal(), bekle[2] if bekle[2] in x[1] else x[1], "all " in calls()))
        check("kapatma zorlamaz", True, (setup(**COK), dene("guctoplu", guc="shutdown", ayar="konuk=101:eski"), "--force-stop 0 --timeout 180 --vms 101" in calls())[2])
        for ad, kw, guc_, sec, aranan in (("adı değişmiş", {}, "shutdown", "101:eski,104:baska", "adı değişmiş"), ("olmayan", {}, "start", "999:x", "yok ya da"), ("kalıp", {}, "start", "900:kalip", "yok ya da"), ("yinelenen", {}, "start", "102:dns,102:dns", "anlaşılamadı"), ("boş", {}, "start", "", "anlaşılamadı"), ("zorla durdurma", {}, "stop", "101:eski", "Güç işlemi"), ("seçenek sızdırma", {}, "start", "102:dns,--force", "anlaşılamadı")):
            setup(**{**COK, **kw})
            x = dene("guctoplu", guc=guc_, ayar="konuk=" + sec)
            check("toplu red: " + ad, (1, True, False), (x[0], aranan in x[1], "all " in calls()))
        degis(vm={**COK["vm"], "103": {**COK["vm"]["103"], "tags": "keylab-vm", "ide3": "local:iso/keylab-ayar-103.iso,media=cdrom"}})
        check("toplu red: kurulumu bitmemiş", (1, True), (lambda x: (x[0], "kurulumu tamamlayın" in x[1]))(dene("guctoplu", guc="start", ayar="konuk=102:dns,103:kapali")))

        print("-- ek disk")
        for ad, hedef, kw, bekle in (("VM", ISTEK_VM, {}, "qm set 101 --scsi1 local-lvm:20"), ("container", ISTEK_CT, {"ayar": "yol=/mnt/veri"}, "pct set 102 --mp0 local-lvm:20,mp=/mnt/veri,backup=1")):
            yaz()
            check(ad + " diski", (0, [bekle]), (lambda x: (x[0], x[2]))(dene("diskekle", boyut="disk=20", depo="local-lvm", **hedef, **kw)))
        for ad, hedef, kw, aranan in (("boyutsuz", ISTEK_VM, {"boyut": ""}, "boyutu"), ("seçenekli boyut", ISTEK_VM, {"boyut": "disk=20,x=1"}, "boyutu"), ("uymayan depo", ISTEK_VM, {"depo": "local"}, "VM diski"), ("başkasının VM'inde klasör", ISTEK_VM, {"ayar": "yol=/mnt/a"}, "yalnız KeyLab"), ("container'da klasörsüz", ISTEK_CT, {}, "klasör"),
                                      *((f"klasör {y}", ISTEK_CT, {"ayar": "yol=" + y}, "gibi olmalı") for y in ("/etc/x", "/mnt", "/mnt/../etc", "/mnt/a,ro=1", "mnt/a", "/var/log/x"))):
            yaz()
            red("disk " + ad, "diskekle", aranan, **{"boyut": "disk=20", "depo": "local-lvm", **hedef, **kw})
        yaz()
        degis(ct={"102": {**state()["ct"]["102"], "mp0": "local-lvm:y,mp=/mnt/veri,size=20G"}})
        for y in ("/mnt/veri", "/mnt/veri/alt"):
            red("dolu klasör " + y, "diskekle", "zaten bir disk", boyut="disk=20", depo="local-lvm", ayar="yol=" + y, **ISTEK_CT)
        yaz()
        degis(ct={"102": {**state()["ct"]["102"], "status": "running"}}, icerde={"ls": "dosya\n"})
        red("içi dolu klasör", "diskekle", "boş değil", boyut="disk=20", depo="local-lvm", ayar="yol=/mnt/veri", **ISTEK_CT)
        BAG = {"boyut": "disk=20", "depo": "local-lvm", "konuk": "vm 105 web1", "ayar": "yol=/mnt/veri"}
        ACIK = {"status": "running", "ide2": "none,media=cdrom", "ide3": "none,media=cdrom"}

        def bagla(x=None, vmx=None, **kw):
            kurulu(x, {**ACIK, **(vmx or {})}, **kw)
            return dene("diskekle", **BAG)
        rc, ekran, c = bagla()
        seri = re.search(r"serial=(keylab[0-9a-f]{12})$", c[0]) if rc == 0 and c else None
        check("KeyLab VM'inde disk bağlanır; betik yalnız yeni diskin seri numarasını alır", (0, True, True), (rc, bool(seri) and c == ["qm set 105 --scsi1 local-lvm:20,discard=on,serial=" + seri.group(1)], bool(seri) and (b / "betik").read_text() == seri.group(1) + " /mnt/veri") if rc == 0 else (rc, ekran))
        rc, ekran, c = bagla(baglarc=1)
        check("bağlanamazsa işlem düşer, diski bildirir", (3, True), (rc, "(scsi1)" in ekran and "yeni disk boş değil" in ekran))
        for ad, x, vmx, aranan in (("kapalı VM'de klasör", {}, {"status": "stopped"}, "açık ve yanıt veren"), ("yanıt vermeyen VM", {}, {"kurulu": False}, "açık ve yanıt veren"), ("dolu klasör", {"ls": "a\n"}, {}, "boş değil"), ("bağlı ya da fstab'da yazılı klasör", {"findmnt": "x\n"}, {}, "zaten bir disk")):
            rc, ekran, c = bagla(x, vmx)
            check("disk bağlama reddi: " + ad, (1, True, []), (rc, aranan in ekran, c))
        KALAN = {"scsi1": "local-lvm:vm-105-disk-2,discard=on,serial=keylab0123456789ab,size=20G"}
        check("yarım kalan disk yeniden kullanılır", (0, [], "keylab0123456789ab /mnt/veri", True), (lambda x: (x[0], x[2], (b / "betik").read_text(), "önceki denemeden kalan" in x[1]))(bagla({}, KALAN)))
        check("boyutu başka olan kullanılmaz", (0, True), (lambda x: (x[0], len(x[2]) == 1 and x[2][0].startswith("qm set 105 --scsi2 ")))(bagla({}, {"scsi1": KALAN["scsi1"].replace("20G", "200G")})))
        check("dolu olan atlanır, yeni disk eklenir", (3, True), (lambda x: (x[0], len(x[2]) == 1 and x[2][0].startswith("qm set 105 --scsi2 ")))(bagla({}, KALAN, baglarc=1)))
        check("yarım kalan yine görünmezse ikincisi eklenmez", (3, [], True), (lambda x: (x[0], x[2], "(scsi1)" in x[1] and "görünmedi (görünenler: sda sr0)" in x[1]))(bagla({}, KALAN, baglarc=1, baglaerr="disk-gorunmedi: sda sr0\n")))
        kurulu({"findmnt": None}, ACIK, nerede="keylab0123456789ab /mnt/veri\nkeylab0123456789ac \ndrive /mnt/x\n")
        q105 = b / "etc/pve/qemu-server/105.conf"
        onceki = q105.read_text() if q105.exists() else None
        q105.write_text("boot: order=scsi0\nscsi0: local-lvm:vm-105-disk-0,size=80G\nscsi1: %s\nscsi2: %s\nscsi3: local-lvm:vm-105-disk-5,size=3G\n" % (KALAN["scsi1"], KALAN["scsi1"].replace("89ab", "89ac")))
        check("VM diskinin klasörü okunur; bağlı olmayan boş kalır", [("scsi1", "/mnt/veri"), ("scsi2", ""), ("scsi3", "")], [(d["name"], d["path"]) for g in json.loads(run("oku")[1])["guests"] if g["id"] == "105" for d in g["disks"]])
        q105.unlink() if onceki is None else q105.write_text(onceki)
        ESKIDEN = {"findmnt": None, "findmntfstab": "/mnt/veri UUID=x ext4\n"}
        check("silinen diskten kalan satır engel değildir", (0, True, "/mnt/veri"), (lambda x: (x[0], len(x[2]) == 1, (b / "fstab").read_text()))(bagla(ESKIDEN)))
        rc, ekran, c = bagla(ESKIDEN, fstabrc=1)
        check("başkasının satırı engeldir", (1, True, []), (rc, "zaten bir disk" in ekran, c))
        # betik gerçekten koşar: disk ancak kartlar yeniden taranınca görünür
        y = b / "tarama"
        (y / "bin").mkdir(parents=True)
        (y / "bin/sleep").write_text("#!/bin/sh\n[ ! -s '%s/rescan' ] || printf '\\000\\200\\000\\007keylab1' > '%s/block/sdb/device/vpd_pg80'\n" % (y, y))
        for d, icerik in (("sda", b"\0\x80\0\7keylab2"), ("sdb", None)):
            (y / "block" / d / "device").mkdir(parents=True)
            if icerik:
                (y / "block" / d / "device/vpd_pg80").write_bytes(icerik)
        (y / "bin/lsblk").write_text("#!/bin/sh\necho \"$@\" >> '%s/lsblk'\nexit 1\n" % y)
        for p in (y / "bin").iterdir():
            p.chmod(0o755)
        betik = re.search(r'BAGLA = r"""(.*?)"""', SCRIPT, re.S).group(1)
        for eski_, yeni_ in (("PATH=", "PATH=%s/bin:" % y), ("/sys/block", str(y / "block")), ("/sys/bus/pci/rescan", str(y / "rescan")), ("! -b", "! -n")):
            betik = betik.replace(eski_, yeni_)
        cikti = subprocess.run(["/bin/sh", "-c", betik, "sh", "keylab1", "/yok"], capture_output=True, text=True, timeout=30).stderr.strip()
        check("bağlama betiği kartları yeniden taratıp diski seri numarasından bulur", ("disk-dolu", "-nro NAME /dev/sdb"), (cikti, (y / "lsblk").read_text().strip()))
        for ad_ in ("NEREDE", "ESKI", "EKBUYUT"):
            check(ad_ + " geçerli sh", 0, subprocess.run(["/bin/sh", "-n"], input=re.search(ad_ + r' = r"""(.*?)"""', SCRIPT, re.S).group(1), text=True).returncode)
        check("bağlama betiği geçerli sh", 0, subprocess.run(["/bin/sh", "-n"], input=re.search(r'BAGLA = r"""(.*?)"""', SCRIPT, re.S).group(1), text=True).returncode)

        print("-- ek disk silme")
        DV, DC = {"ayar": "disk=scsi1 gb=500", **ISTEK_VM}, {"ayar": "disk=mp0 gb=20", **ISTEK_CT}

        def diskli_konuk(vm=None, ct=None, **kw):
            setup(**kw)
            s = state()
            s["vm"]["101"].update({"status": "stopped", "boot": "order=scsi0", "scsi0": "local-lvm:vm-101-disk-0,size=80G", "scsi1": "local-lvm:vm-101-disk-1,size=500G", **(vm or {})})
            s["ct"]["102"].update({"rootfs": "local-lvm:vm-102-disk-0,size=8G", "mp0": "local-lvm:vm-102-disk-1,mp=/mnt/veri,size=20G", **(ct or {})})
            degis(**s)
        diskli_konuk()
        check("VM'in ek diski silinir, açılış diski durur", (0, ["qm unlink 101 --idlist scsi1 --force 1"], True, False), (lambda x: (x[0], x[2], "scsi0" in state()["vm"]["101"], "scsi1" in state()["vm"]["101"]))(dene("disksil", **DV)))
        diskli_konuk()
        check("container'da önce ayrılır, sonra silinir", (0, ["pct set 102 --delete mp0", "pct set 102 --delete unused0"], False), (lambda x: (x[0], x[2], "unused0" in state()["ct"]["102"]))(dene("disksil", **DC)))
        for ad, kur, kw, aranan in (("açılış diski", {}, {**DV, "ayar": "disk=scsi0 gb=80"}, "bulunamadı"), ("rootfs", {}, {**DC, "ayar": "disk=rootfs gb=8"}, "bulunamadı"), ("boyutu değişmiş", {}, {**DV, "ayar": "disk=scsi1 gb=20"}, "değişmiş"), ("boyutsuz", {}, {**DV, "ayar": "disk=scsi1"}, "değişmiş"),
                                    ("olmayan", {}, {**DV, "ayar": "disk=scsi9 gb=1"}, "bulunamadı"), ("iki disk", {}, {**DV, "ayar": "disk=scsi1,scsi0 gb=500"}, "bulunamadı"), ("açık", {"vm": {"status": "running"}}, DV, "Önce kapatın"), ("başkasının diski", {"vm": {"scsi1": "local-lvm:vm-1010-disk-1,size=500G"}}, DV, "kendi diski değil"),
                                    ("bağlı klasör", {"ct": {"mp0": "/srv/x,mp=/mnt/veri,size=20G"}}, DC, "kendi diski değil"), ("açılışı belirsiz", {"vm": {"boot": "order=net0"}}, DV, "açılış diski")):
            diskli_konuk(**kur)
            red("disk silme: " + ad, "disksil", aranan, **kw)
        Q101.write_text("scsi1: local-lvm:vm-101-disk-1,size=500G\n\n[ilk]\nscsi1: local-lvm:vm-101-disk-1,size=500G\n")
        diskli_konuk()
        red("snapshot'ta geçen disk", "disksil", "ilk snapshot'ı", **DV)
        Q101.write_text("x: 1\n\n[ilk]\nscsi1: local-lvm:vm-101-disk-10,size=5G\n")
        diskli_konuk()
        check("benzer adlı disk engel değildir", 0, dene("disksil", **DV)[0])
        diskli_konuk(silinmez=1)
        check("Proxmox silmezse hata", (1, True), (lambda x: (x[0], "scsi1 olarak duruyor" in x[1]))(dene("disksil", **DV)))

        print("-- disk büyütme ve taşıma")
        check("okuma açılış diskini ve deposunu yazar", [{"name": "scsi0", "size": 80, "path": "", "store": "local-lvm"}], (lambda: (Q101.write_text("boot: order=scsi0\nscsi0: local-lvm:vm-101-disk-0,size=80G\n"), [g["root"] for g in json.loads(run("oku")[1])["guests"] if g["id"] == "101"])[1])())
        Q101.write_text("x: 1\n")
        BV, BC = {**ISTEK_VM, "ayar": "disk=scsi1 gb=500 yeni=600"}, {**ISTEK_CT, "ayar": "disk=mp0 gb=20 yeni=30"}
        for kw, komut_, soz in ((BV, "qm resize 101 scsi1 600G", "kendiliğinden büyümez"), (BC, "pct resize 102 mp0 30G", "mp0 30 GB oldu.")):
            diskli_konuk()
            check("ek disk büyür: " + komut_, (0, [komut_], True), (lambda x: (x[0], x[2], soz in x[1]))(dene("diskbuyut", **kw)))
        for ad, ayar_, aranan in (("küçültme", "disk=scsi1 gb=500 yeni=400", "yalnız büyütülebilir"), ("aynı boyut", "disk=scsi1 gb=500 yeni=500", "yalnız büyütülebilir"), ("açılış diski", "disk=scsi0 gb=80 yeni=90", "bulunamadı"), ("boyutu değişmiş", "disk=scsi1 gb=5 yeni=600", "değişmiş"), ("artı işaretli", "disk=scsi1 gb=500 yeni=+5", "anlaşılamadı")):
            diskli_konuk()
            red("disk büyütme: " + ad, "diskbuyut", aranan, **{**BV, "ayar": ayar_})
        BK = {"konuk": "vm 105 web1", "ayar": "disk=scsi1 gb=20 yeni=40"}
        KEND = {**ACIK, "boot": "order=scsi0", "scsi0": "local-lvm:vm-105-disk-0,size=80G", "scsi1": "local-lvm:vm-105-disk-5,serial=keylab0123456789ab,size=20G"}
        kurulu(None, KEND, nerede="keylab0123456789ab /mnt/veri\n")
        rc, ekran, c = dene("diskbuyut", **BK)
        check("KeyLab'ın bağladığı disk klasörüyle büyür", (0, ["qm resize 105 scsi1 40G"], "keylab0123456789ab 40", True), (rc, c, (b / "betik").read_text(), "/mnt/veri büyüdü" in ekran))
        kurulu(None, KEND, nerede="keylab0123456789ab /mnt/veri\n", ekrc=1)
        check("klasör büyümezse yarım kalır", (3, True), (lambda x: (x[0], "aynı boyutla yeniden" in x[1]))(dene("diskbuyut", **BK)))
        kurulu(None, KEND, nerede="keylab0123456789ab /mnt/veri\n")
        check("aynı boyutla yalnız klasör büyür", (0, [], "keylab0123456789ab 20"), (lambda x: (x[0], x[2], (b / "betik").read_text()))(dene("diskbuyut", **{**BK, "ayar": "disk=scsi1 gb=20 yeni=20"})))
        y = b / "buyume"
        (y / "bin").mkdir(parents=True)
        for d, seri_, boy_ in (("sda", b"\0\x80\0\7keylab2", 9 * 2097152), ("sdb", b"\0\x80\0\7keylab1", 5 * 2097152)):
            (y / "block" / d / "device").mkdir(parents=True)
            (y / "block" / d / "device/vpd_pg80").write_bytes(seri_)
            (y / "block" / d / "size").write_text("%d\n" % boy_)
        (y / "bin/sleep").write_text("#!/bin/sh\n[ ! -s '%s/block/sdb/device/rescan' ] || echo %d > '%s/block/sdb/size'\n" % (y, 10 * 2097152, y))
        (y / "bin/resize2fs").write_text("#!/bin/sh\necho \"$@\" > '%s/fs'\n" % y)
        for p in (y / "bin").iterdir():
            p.chmod(0o755)
        betik = re.search(r'EKBUYUT = r"""(.*?)"""', SCRIPT, re.S).group(1).replace("PATH=", "PATH=%s/bin:" % y).replace("/sys/block", str(y / "block"))
        o = subprocess.run(["/bin/sh", "-c", betik, "sh", "keylab1", "10"], capture_output=True, text=True, timeout=30)
        check("büyütme betiği doğru diski yeni boyut görününce büyütür", (0, "/dev/sdb", False), (o.returncode, (y / "fs").read_text().strip(), (y / "block/sda/device/rescan").exists()))

        depolu = [{"storage": "local-lvm", "type": "lvmthin", "active": 1, "content": "images,rootdir", "avail": 9 * GIB}, {"storage": "hizli", "type": "zfspool", "active": 1, "content": "images,rootdir", "avail": GIB}, {"storage": "nas", "type": "nfs", "active": 1, "content": "images", "avail": GIB}]
        TV, TC = {**ISTEK_VM, "ayar": "disk=scsi1 gb=500", "depo": "hizli"}, {**ISTEK_CT, "ayar": "disk=mp0 gb=20", "depo": "hizli"}
        for kw, vm_, komut_ in ((TV, {"status": "running"}, "qm disk move 101 scsi1 hizli --delete 1"), ({**TV, "ayar": "disk=scsi0 gb=80", "depo": "nas"}, None, "qm disk move 101 scsi0 nas --delete 1 --format qcow2"), (TC, None, "pct move-volume 102 mp0 hizli --delete 1"), ({**TC, "ayar": "disk=rootfs gb=8"}, None, "pct move-volume 102 rootfs hizli --delete 1")):
            diskli_konuk(vm=vm_, depo=depolu)
            check("disk taşınır: " + komut_, (0, [komut_], False), (lambda x: (x[0], x[2], "UYARI" in x[1]))(dene("disktasi", **kw)))
        for ad, kur, kw, aranan in (("aynı depo", {}, {**TV, "depo": "local-lvm"}, "zaten bu depoda"), ("olmayan depo", {}, {**TV, "depo": "yok"}, "Depo etkin değil"), ("container tutmayan depo", {}, {**TC, "depo": "nas"}, "CT diski tutmuyor"), ("açık container", {"ct": {"status": "running"}}, TC, "Önce kapatın"),
                                    ("boyutu değişmiş", {}, {**TV, "ayar": "disk=scsi1 gb=5"}, "değişmiş"), ("CD sürücüsü", {"vm": {"ide2": "local:iso/x.iso,media=cdrom,size=4G"}}, {**TV, "ayar": "disk=ide2 gb=4"}, "bulunamadı"), ("başkasının diski", {"vm": {"scsi1": "local-lvm:vm-1010-disk-1,size=500G"}}, TV, "kendi diski değil")):
            diskli_konuk(depo=depolu, **kur)
            red("disk taşıma: " + ad, "disktasi", aranan, **kw)
        Q101.write_text("x: 1\n\n[ilk]\nscsi1: local-lvm:vm-101-disk-1,size=500G\n")
        diskli_konuk(depo=depolu)
        red("disk taşıma: snapshot'ta geçen disk", "disktasi", "ilk snapshot'ı", **TV)
        Q101.write_text("x: 1\n")
        diskli_konuk(depo=depolu, tasinmaz=1)
        check("taşınamazsa disk yerinde kalır", (1, True), (lambda x: (x[0], "eski yerinde duruyor: no space left" in x[1]))(dene("disktasi", **TV)))
        diskli_konuk(depo=depolu, eskikalir=1)
        check("eski kopya kalırsa uyarır", (0, True), (lambda x: (x[0], "silinemedi (unused0): local-lvm deposunda" in x[1]))(dene("disktasi", **TV)))

        print("-- ağ kartları")
        MAC, MAC2 = "BC:24:11:AA:00:01", "BC:24:11:00:00:01"
        N0 = "virtio=" + MAC + ",bridge=vmbr0,firewall=1,tag=5,rate=10"

        def agli(**kw):
            setup(ag=["vmbr0", "vmbr1"], **kw)
            s = state()
            s["vm"]["101"].update({"net0": N0, "net2": "e1000=BC:24:11:AA:00:03,bridge=vmbr1,link_down=1"})
            s["ct"]["102"]["net0"] = "name=eth0,bridge=vmbr0,hwaddr=" + MAC2 + ",ip=dhcp,type=veth"
            degis(**s)

        agli()
        Q101.write_text("net10: virtio=" + MAC + ",bridge=vmbr0\nnet2: e1000=bc:24:11:aa:00:03,bridge=vmbr1,tag=7,link_down=1\n")
        check("kartlar sırayla okunur", [{"name": "net2", "mac": "BC:24:11:AA:00:03", "bridge": "vmbr1", "vlan": 7, "up": False, "address": ""}, {"name": "net10", "mac": MAC, "bridge": "vmbr0", "vlan": 0, "up": True, "address": ""}], json.loads(run("oku")[1])["guests"][0]["nets"])
        for ad, is_, kw, ayar_, bekle in (("VM'e kart, boş yere", "kartekle", ISTEK_VM, "ag=vmbr1 vlan=20", "qm set 101 --net1 virtio,bridge=vmbr1,tag=20"), ("container'a DHCP kartı", "kartekle", ISTEK_CT, "ag=vmbr1 ip=dhcp", "pct set 102 --net1 name=eth1,bridge=vmbr1,ip=dhcp"),
                                          ("container'a sabit adresli kart", "kartekle", ISTEK_CT, "ag=vmbr1 ip=10.0.0.5/24", "pct set 102 --net1 name=eth1,bridge=vmbr1,ip=10.0.0.5/24"),
                                          ("köprü değişir, öbür ayarlar kalır", "kartayarla", ISTEK_VM, f"kart=net0 mac={MAC} ag=vmbr1", f"qm set 101 --net0 virtio={MAC},firewall=1,rate=10,bridge=vmbr1,tag=5"), ("VLAN kalkar", "kartayarla", ISTEK_VM, f"kart=net0 mac={MAC} vlan=yok", f"qm set 101 --net0 virtio={MAC},firewall=1,rate=10,bridge=vmbr0"),
                                          ("bağlantı kesilir", "kartayarla", ISTEK_VM, f"kart=net0 mac={MAC} bagli=0", f"qm set 101 --net0 virtio={MAC},firewall=1,rate=10,bridge=vmbr0,tag=5,link_down=1"), ("bağlantı açılır", "kartayarla", ISTEK_VM, "kart=net2 mac=BC:24:11:AA:00:03 bagli=1", "qm set 101 --net2 e1000=BC:24:11:AA:00:03,bridge=vmbr1"),
                                          ("container'da adres kalır", "kartayarla", ISTEK_CT, f"kart=net0 mac={MAC2} ag=vmbr1 vlan=9", f"pct set 102 --net0 name=eth0,hwaddr={MAC2},ip=dhcp,type=veth,bridge=vmbr1,tag=9"), ("kart silinir", "kartsil", ISTEK_VM, f"kart=net0 mac={MAC}", "qm set 101 --delete net0")):
            agli()
            check("ağ: " + ad, (0, [bekle]), (lambda x: (x[0], x[2]) if x[0] == 0 else x)(dene(is_, ayar=ayar_, **kw)))
        for ad, is_, kw, ayar_, aranan in (("olmayan köprü", "kartekle", ISTEK_VM, "ag=vmbr9", "köprüsü bulunamadı"), ("köprüsüz", "kartekle", ISTEK_VM, "vlan=5", "köprüsünü seçin"), ("köprüde seçenek", "kartekle", ISTEK_VM, "ag=vmbr0,firewall=0", "köprüsü bulunamadı"), ("VLAN 4095", "kartekle", ISTEK_VM, "ag=vmbr0 vlan=4095", "1-4094"), ("VLAN metni", "kartekle", ISTEK_VM, "ag=vmbr0 vlan=5,x", "1-4094"),
                                           ("VM'de adres", "kartekle", ISTEK_VM, "ag=vmbr0 ip=dhcp", "içinden ayarlanır"), ("bozuk adres", "kartekle", ISTEK_CT, "ag=vmbr0 ip=10.0.0.5", "Sabit IP"), ("MAC tutmaz", "kartayarla", ISTEK_VM, f"kart=net0 mac={MAC2} ag=vmbr1", "değişmiş"), ("MAC'siz", "kartsil", ISTEK_VM, "kart=net0", "değişmiş"), ("olmayan kart", "kartsil", ISTEK_VM, f"kart=scsi0 mac={MAC}", "bulunamadı"),
                                           ("değişiklik yok", "kartayarla", ISTEK_VM, f"kart=net0 mac={MAC} ag=vmbr0 vlan=5 bagli=1", "Değişecek bir şey yok"), ("bozuk bağlı", "kartayarla", ISTEK_VM, f"kart=net0 mac={MAC} bagli=2", "anlaşılamadı"), ("ad değişmiş", "kartsil", {"konuk": "vm 101 baska"}, f"kart=net0 mac={MAC}", "artık")):
            agli()
            red("ağ " + ad, is_, aranan, ayar=ayar_, **kw)
        agli(dolu=["10.0.0.5"])
        red("ağ dolu adres", "kartekle", "başka bir cihaz", ayar="ag=vmbr1 ip=10.0.0.5/24", **ISTEK_CT)
        agli(yanit={"qm set": "hotplug problem"})
        check("ağ: Proxmox reddederse neden yazılır", (1, True), (lambda x: (x[0], "hotplug problem" in x[1]))(dene("kartsil", ayar=f"kart=net0 mac={MAC}", **ISTEK_VM)))
        agli()
        Q101.write_text("x: 1\n\n[PENDING]\ndelete: net0\n")
        check("canlı çıkarılamayan kart yeniden başlatmayı bekler", (0, True), (lambda x: (x[0], "Yeniden başlatınca geçerli olur" in x[1]))(dene("kartsil", ayar=f"kart=net0 mac={MAC}", **ISTEK_VM)))

        print("-- NFS deposu, güncellemeler")
        N = "ad=nas sunucu=192.0.2.9 yol=/volume1/yedek icerik=backup,iso"
        setup()
        check("NFS eklenir", (0, ["pvesm add nfs nas --server 192.0.2.9 --export /volume1/yedek --content backup,iso"]), (lambda x: (x[0], x[2]) if x[0] == 0 else x)(dene("depoekle", ayar=N)))
        for eski, yeni in (("ad=nas", "ad=local"), ("ad=nas", "ad=-x"), ("ad=nas", "ad=n"), ("192.0.2.9", "--x"), ("192.0.2.9", "a;b"), ("/volume1/yedek", "yedek"), ("/volume1/yedek", "/a/../b"), ("/volume1/yedek", "/"), ("backup,iso", "snippets"), ("backup,iso", "iso,iso"), (" icerik=backup,iso", ""), (" yol=/volume1/yedek", ""), ("iso", "iso options=x")):
            setup()
            red(f"NFS {eski} → {yeni}", "depoekle", "", ayar=N.replace(eski, yeni))
        for k, aranan in (("nfsyok", "mount error"), ("nfspasif", "etkin değil")):
            setup(**{k: True})
            check("NFS " + k, (1, True), (lambda x: (x[0], aranan in x[1]))(dene("depoekle", ayar=N)))

        print("-- SMB ve klasör deposu, düzenleme, kaldırma")
        M, SMBP = "tur=smb ad=nas sunucu=192.0.2.9 paylasim=yedek$ kullanici=ayse icerik=backup", "Gizli '{{ 2 }}\" ş"
        setup()
        rc, out, err = run("depoeklesmb", ayar=M, parola=SMBP)
        check("SMB: parola yalnız pvesm'in stdin'inde", (0, ["pvesm add cifs nas --server 192.0.2.9 --share 'yedek$' --username ayse --content backup --password"], SMBP + "\n", False, "Depo eklendi: nas (//192.0.2.9/yedek$)."),
              (rc, degistirdi(), (b / "smbparola").read_text(), SMBP in calls() + out + err, out.strip()) if rc == 0 else (rc, err))
        setup()
        check("SMB: kullanıcısız paylaşım parolasız eklenir", (0, ["pvesm add cifs nas --server 192.0.2.9 --share yedek --content backup"]), (lambda rc: (rc, degistirdi()))(run("depoekle", ayar="tur=smb ad=nas sunucu=192.0.2.9 paylasim=yedek icerik=backup")[0]))
        setup()
        check("SMB: denetim bir şey değiştirmez", (0, [], True), (lambda x: (x[0], degistirdi(), "Parola sorulacak" in x[1]))(run("depodenetle", ayar=M)))
        setup(nfsyok="session setup failed: NT_STATUS_LOGON_FAILURE")
        check("SMB: yanlış parola anlaşılır yazılır", (1, True), (lambda x: (x[0], "girişi reddetti" in x[2]))(run("depoeklesmb", ayar=M)))
        for ad_, is_, kw, aranan in (("parolasız kullanıcı", "depoekle", {"ayar": M}, "terminalde sorulur"), ("kullanıcısız parola", "depoeklesmb", {"ayar": M.replace(" kullanici=ayse", "")}, "storage_add kullanılır"), ("boş parola", "depoeklesmb", {"ayar": M, "parola": ""}, "Parola boş"),
                                     ("satır sonlu parola", "depoeklesmb", {"ayar": M, "parola": "a\nb"}, "Parola"), ("paylaşımda /", "depodenetle", {"ayar": M.replace("yedek$", "a/b")}, "Paylaşım adı"), ("seçenek gibi paylaşım", "depodenetle", {"ayar": M.replace("yedek$", "--x")}, "Paylaşım adı"),
                                     ("seçenek gibi kullanıcı", "depodenetle", {"ayar": M.replace("ayse", "-x")}, "kullanıcı adı"), ("NFS alanı", "depodenetle", {"ayar": M + " yol=/x"}, "anlaşılamadı"), ("tür", "depoekle", {"ayar": N + " tur=ceph"}, "Depo türü")):
            setup()
            red("SMB " + ad_, is_, aranan, **kw)
        for k in ("mnt/disk1/depo", "srv/kok", "var/depo", "proc"):
            (b / k).mkdir(parents=True, exist_ok=True)
        (b / "mnt/kisa").symlink_to(b / "srv/kok")
        (b / "proc/mounts").write_text("/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 /mnt/disk1 ext4 rw 0 0\n/dev/sdc1 /mnt/disk ext4 rw 0 0\n192.0.2.9:/v /mnt/pve/nas nfs4 rw 0 0\n")
        K = "tur=klasor ad=disk1 yol=/mnt/disk1/depo icerik=backup"
        setup()
        check("klasör: ayrı diskteyse bağlama noktası yazılır", (0, ["pvesm add dir disk1 --path /mnt/disk1/depo --content backup --is_mountpoint /mnt/disk1"], False), (lambda x: (x[0], degistirdi(), "UYARI" in x[1]))(run("depoekle", ayar=K)))
        check("aynı klasör ikinci kez eklenmez", (1, True), (lambda x: (x[0], "zaten disk1 deposu" in x[2]))(run("depoekle", ayar=K.replace("ad=disk1", "ad=iki"))))
        setup()
        check("klasör: kök diskteyse uyarır", (0, ["pvesm add dir disk1 --path /srv/kok --content backup"], True), (lambda x: (x[0], degistirdi(), "UYARI" in x[1]))(run("depoekle", ayar=K.replace("/mnt/disk1/depo", "/srv/kok"))))
        for yol, aranan in (("/mnt/yok", "klasörü yok"), ("/var/depo", "sistem klasörü"), ("/mnt/pve/nas", "sistem klasörü"), ("/mnt/kisa", "symlink"), ("/mnt/../etc", "gibi olmalı"), ("/", "gibi olmalı")):
            setup()
            red("klasör " + yol, "depoekle", aranan, ayar=K.replace("/mnt/disk1/depo", yol))
        for ayar_, komut in (("ad=nfs icerik=backup,images", "pvesm set nfs --content images,snippets,backup"), ("ad=nfs acik=1", "pvesm set nfs --disable 0"), ("ad=local icerik=iso,vztmpl,backup,images", "pvesm set local --content iso,vztmpl,backup,images")):
            setup()
            degis(depo=[{**d, "active": 1} for d in state()["depo"]])
            check("düzenleme: " + ayar_, (0, [komut]), (lambda x: (x[0], degistirdi()) if x[0] == 0 else x)(run("depoayarla", ayar=ayar_)))
        setup(ayarlar=[{"storage": "local", "content": "vm-vol,snippets"}])
        check("yeni Proxmox'un içerik adı korunur", (0, ["pvesm set local --content vm-vol,snippets,iso"]), (lambda rc: (rc, degistirdi()))(run("depoayarla", ayar="ad=local icerik=images,iso")[0]))
        setup()
        check("açılan depoya ulaşılamazsa yarım kalır", (3, True), (lambda x: (x[0], "ulaşılamıyor" in x[2]))(run("depoayarla", ayar="ad=nfs acik=1")))
        for ad_, is_, ayar_, aranan in (("kullanılan içerik çıkarılmaz", "depoayarla", "ad=local-lvm icerik=rootdir", "numaralı makinenin"), ("kullanılan depo kapatılmaz", "depoayarla", "ad=local-lvm acik=0", "numaralı makinenin"), ("yedeğin deposu kapatılmaz", "depoayarla", "ad=local acik=0", "zamanlanmış"),
                                        ("yedek içeriği çıkarılmaz", "depoayarla", "ad=local icerik=iso,vztmpl", "zamanlanmış"), ("boş düzenleme", "depoayarla", "ad=local", "Değişecek"), ("bozuk açık", "depoayarla", "ad=local acik=2", "Değişecek"), ("olmayan depo", "depoayarla", "ad=yok acik=1", "Böyle bir depo"),
                                        ("local kaldırılmaz", "depokaldir", "ad=local", "kendi deposudur"), ("kullanılan depo kaldırılmaz", "depokaldir", "ad=local-lvm", "numaralı makinenin"), ("olmayan depo kaldırılmaz", "depokaldir", "ad=--all", "Böyle bir depo")):
            setup()
            red(ad_, is_, aranan, ayar=ayar_)
        setup()
        check("kaldırma: kayıt silinir, bağlı olmayan ayrılmaz", (0, ["pvesm remove nfs"], True), (lambda x: (x[0], degistirdi(), "dokunulmadı" in x[1]))(run("depokaldir", ayar="ad=nfs")))
        for kw, uyari in (({}, False), ({"umountrc": 1}, True)):
            setup(**kw)
            run("depoekle", ayar=N)
            (b / "cagri").write_text("")
            check(f"kaldırma: ağ bağlantısı ayrılır {kw}", (0, ["pvesm remove nas", "umount -l -c /mnt/pve/nas"], uyari), (lambda x: (x[0], degistirdi(), "UYARI" in x[1]))(run("depokaldir", ayar="ad=nas")))
        setup(kalir=True)
        check("Proxmox kaldırmazsa hata", (1, True), (lambda x: (x[0], "duruyor" in x[2]))(run("depokaldir", ayar="ad=nfs")))
        setup(zaman=[{"id": "x", "storage": "nfs", "schedule": "01:00"}])
        red("zamanlanmış yedeğin deposu kaldırılmaz", "depokaldir", "zamanlanmış", ayar="ad=nfs")
        setup(guncelleniyor=True)
        red("iş sürerken kaldırılmaz", "depokaldir", "güncelleme sürüyor", ayar="ad=nfs")
        (b / "mnt/pve/hazir").mkdir(parents=True, exist_ok=True)
        (b / "proc/mounts").write_text("/dev/sdb1 /mnt/pve/hazir ext4 rw 0 0\n")
        setup()
        check("hazırlanmış disk yeniden depo olur", (0, ["pvesm add dir hazir --path /mnt/pve/hazir --content backup --is_mountpoint /mnt/pve/hazir"]), (lambda rc: (rc, degistirdi()))(run("depoekle", ayar="tur=klasor ad=hazir yol=/mnt/pve/hazir icerik=backup")[0]))

        print("-- sunucunun diskleri")
        for k in ("sdb", "sdc"):                                                      # sda yok: açılamayan disk meşguldür
            (b / "dev" / k).touch()
        (b / "dev/disk/by-id").mkdir(parents=True, exist_ok=True)
        (b / "dev/sdb1").touch()
        (b / "dev/disk/by-id/ata-yeni").symlink_to(b / "dev/sdb")
        oku_ = lambda: {d["path"]: d for d in json.loads(run("oku")[1])["hostDisks"]}  # noqa: E731
        (b / "proc/mounts").write_text("/dev/sdb1 /mnt/b ext4 rw 0 0\n/dev/sdbc1 /mnt/bc ext4 rw 0 0\n")
        setup()
        o = oku_()
        check("diskler okunur, tanınmayan yol atlanır", [("/dev/sda", "SISTEM", "ssd", 500, "PASSED", "LVM", ["pve"], [], True), ("/dev/sdb", "YENI", "hdd", 931, "UNKNOWN", "", ["/mnt/b"], [], False), ("/dev/sdc", "ESKI", "usb", 100, "", "ntfs", [], [], False)],
              [tuple(d[k] for k in ("path", "model", "kind", "size", "health", "used", "where", "guests", "busy")) for d in o.values()])
        (b / "proc/mounts").unlink()
        setup(disksiz=True)
        check("diskler okunamazsa null, okuma sürer", (None, True), (lambda o: (o["hostDisks"], bool(o["guests"])))(json.loads(run("oku")[1])))
        H, Z = "disk=/dev/sdb kimlik=%s tur=ext4 ad=disk1" % o["/dev/sdb"]["id"], "disk=/dev/sdc kimlik=%s" % o["/dev/sdc"]["id"]
        for tur, komut in (("ext4", "directory --name disk1 --device /dev/sdb --filesystem ext4"), ("lvmthin", "lvmthin --name disk1 --device /dev/sdb"), ("zfs", "zfs --name disk1 --devices /dev/sdb --raidlevel single")):
            setup()
            check("hazırlama: " + tur, (0, ["pvesh create /nodes/pve/disks/" + komut + " --add_storage 1"], True), (lambda x: (x[0], degistirdi(), "disk1 deposu oldu" in x[1]) if x[0] == 0 else x)(run("diskhazirla", ayar=H.replace("ext4", tur))))
        setup()
        check("sıfırlama", (0, ["pvesh set /nodes/pve/disks/wipedisk --disk /dev/sdc"], "", True), (lambda x: (x[0], degistirdi(), oku_()["/dev/sdc"]["used"], "Artık boş" in x[1]) if x[0] == 0 else x)(run("disksifirla", ayar=Z)))
        setup(hazirlanmaz="once")
        check("hazırlama başlamadan düşerse disk boş kalır, ayrılan ad silinir", (1, True, True), (lambda x: (x[0], "mkfs failed" in x[2], degistirdi()[-1] == "pvesm remove disk1"))(run("diskhazirla", ayar=H)))
        setup(hazirlanmaz="yarida")
        check("hazırlama yarıda kalırsa söylenir", (3, True, True), (lambda x: (x[0], "mkfs failed. Disk artık boş değil (/dev/sdb)" in x[2], degistirdi()[-1] == "pvesm remove disk1"))(run("diskhazirla", ayar=H)))
        def iki(boyut=931 * GIB, **x):                                                # sdc boş ikinci disk olur
            setup()
            g = state()["diskler"]
            g[2] = {"devpath": "/dev/sdc", "model": "YENI", "serial": "S9", "size": boyut, "type": "hdd", **x}
            degis(diskler=g)
            k = oku_()
            (b / "cagri").write_text("")
            return "disk=/dev/sdb kimlik=%s disk2=/dev/sdc kimlik2=%s tur=zfs ad=ayna" % (k["/dev/sdb"]["id"], k["/dev/sdc"]["id"])
        for ad_, fark in (("eş", 0), ("16 MB farklı", 16 * 1024 ** 2)):
            A = iki(931 * GIB + fark)
            check("ZFS aynası: " + ad_, (0, ["pvesh create /nodes/pve/disks/zfs --name ayna --devices /dev/sdb,/dev/sdc --raidlevel mirror --add_storage 1"], True), (lambda x: (x[0], degistirdi(), "/dev/sdb ve /dev/sdc, ayna deposu oldu (ZFS aynası" in x[1]) if x[0] == 0 else x)(run("diskhazirla", ayar=A)))
        for ad_, kw, degisim, aranan in (("farklı boyut", {"boyut": 931 * GIB + 16 * 1024 ** 2 + 1}, None, "aynı boyutta"), ("dolu ikinci disk", {"used": "ntfs"}, None, "/dev/sdc boş değil"), ("aynı seri no", {"serial": "S2"}, None, "iki ayrı disk"), ("ZFS dışı tür", {}, ("tur=zfs", "tur=ext4"), "yalnız ZFS"),
                                         ("ikinci kimlik yanlış", {}, ("kimlik2=", "kimlik2=0"), "değişmiş"), ("ikinci disk kimliksiz", {}, (" kimlik2=", " x="), "anlaşılamadı")):
            A = iki(**kw)
            red("ayna: " + ad_, "diskhazirla", aranan, ayar=A.replace(*degisim) if degisim else A)
        A = iki().split()
        red("ayna: disk kendisiyle", "diskhazirla", "iki ayrı disk", ayar=" ".join([*A[:2], A[0].replace("disk=", "disk2="), A[1].replace("kimlik=", "kimlik2="), *A[4:]]))
        red("ayna: yalnız ikinci yol", "diskhazirla", "değişmiş", ayar=" ".join([*A[:3], *A[4:]]))
        A = iki()
        degis(hazirlanmaz="yarida")
        check("ayna yarıda kalırsa dolan disk yazılır", (3, True), (lambda x: (x[0], "boş değil (/dev/sdc)" in x[2]))(run("diskhazirla", ayar=A)))
        setup(silinmezdisk=True)
        check("Proxmox 0 dönse de silinmeyen disk hatadır", (3, True), (lambda x: (x[0], "wipe failed" in x[2]))(run("disksifirla", ayar=Z)))
        (b / "mnt/pve/dolu/x").mkdir(parents=True, exist_ok=True)
        for ad_, is_, ayar_, aranan in (("dolu disk hazırlanmaz", "diskhazirla", Z + " tur=ext4 ad=disk1", "boş değil"), ("boş disk sıfırlanmaz", "disksifirla", H.split(" tur")[0], "zaten boş"), ("kimliksiz", "disksifirla", "disk=/dev/sdc", "değişmiş"), ("başka diskin kimliği", "disksifirla", Z.replace("sdc", "sda"), "değişmiş"),
                                        ("olmayan disk", "disksifirla", Z.replace("sdc", "sdz"), "değişmiş"), ("bilinmeyen tür", "diskhazirla", H.replace("ext4", "xfs"), "Tür"), ("var olan ad", "diskhazirla", H.replace("disk1", "local"), "zaten var"), ("seçenek gibi ad", "diskhazirla", H.replace("disk1", "--x"), "Depo adı"),
                                        ("ayrılmış ad", "diskhazirla", H.replace("disk1", "mirror1"), "başka ad"), ("LVM'in iç adı", "diskhazirla", H.replace("disk1", "a_tdata1"), "başka ad"), ("dolu klasör", "diskhazirla", H.replace("disk1", "dolu"), "klasörü boş değil")):
            setup()
            red("disk: " + ad_, is_, aranan, ayar=ayar_)
        sistem = "disk=/dev/sda kimlik=" + o["/dev/sda"]["id"]
        setup()
        red("sistem diski sıfırlanmaz", "disksifirla", "kullanılıyor (LVM, pve, local-lvm deposu)", ayar=sistem)
        setup(pvs=[])
        red("meşgul disk tek başına da engeldir", "disksifirla", "kullanılıyor (LVM)", ayar=sistem)
        (b / "dev/sda").touch()
        setup()
        red("etkin olmayan LVM grubu depodaysa sıfırlanmaz", "disksifirla", "local-lvm deposu", ayar=sistem)
        (b / "dev/sda").unlink()
        (b / "dev/disk/by-uuid").mkdir(parents=True, exist_ok=True)
        (b / "dev/disk/by-uuid/u-1").symlink_to(b / "dev/sdc")
        (b / "etc/systemd/system").mkdir(parents=True, exist_ok=True)
        birim = b / "etc/systemd/system/mnt-pve-yedek.mount"
        for ad_, baglantiyi_yaz in (("systemd", lambda: birim.write_text("[Mount]\nWhat=/dev/disk/by-uuid/u-1\nWhere=/mnt/pve/yedek\n")), ("fstab", lambda: (b / "etc/fstab").write_text("# x\nUUID=u-1 /mnt/pve ext4 defaults 0 2\nproc /proc proc\n"))):
            baglantiyi_yaz()
            setup()
            degis(ayarlar=[*state()["ayarlar"], {"storage": "yedek", "type": "dir", "path": "/mnt/pve/yedek"}])
            red("bağlanamamış depo diski sıfırlanmaz: " + ad_, "disksifirla", "yedek deposu", ayar=Z)
            setup()
            check("deposu kaldırılmış, bağlı olmayan disk sıfırlanır: " + ad_, 0, run("disksifirla", ayar=Z)[0])
            birim.unlink(missing_ok=True)
        (b / "etc/fstab").unlink()

        print("-- ZFS havuz sağlığı")

        def havuz(ad_, durum, satirlar, tarama="none requested", hata="No known data errors"):
            return "  pool: %s\n state: %s\nstatus: One or more devices\n\tcould not be used: 99%% done\naction: Replace the device.\n  scan: %s\nconfig:\n\n\tNAME  STATE  READ WRITE CKSUM\n\t%s  %s  0  0  0\n%s\n\nerrors: %s\n" % (ad_, durum, tarama, ad_, durum, "\n".join("\t" + x for x in satirlar), hata)
        havuzlar = lambda: json.loads(run("oku")[1])["pools"]  # noqa: E731
        IYI = ["  mirror-0  ONLINE  0  0  0", "    /dev/sda3  ONLINE  0  0  0", "    /dev/sdb1  ONLINE  0  0  0", "spares", "  /dev/sdc1  AVAIL"]
        for ad_, metin, beklenen in (
                ("havuz yok", "no pools available\n", []),
                ("sağlam, yedek disk sorun değil", havuz("rpool", "ONLINE", IYI, "scrub in progress since x\n\t1G, 45.1% done, 1 to go"), [("rpool", "ONLINE", -1, False, [])]),
                ("disk yok: eski adı başka diske bağlanmaz", havuz("ayna", "DEGRADED", ["  mirror-0  DEGRADED  0  0  0", "    /dev/sdb1  ONLINE  0  0  0", "    1234567890  UNAVAIL  0  0  0  was /dev/sdc1"]), [("ayna", "DEGRADED", -1, False, [("/dev/sdc1", "UNAVAIL", 0, "")])]),
                ("adı duran ama açılamayan disk", havuz("ayna", "DEGRADED", ["    /dev/sdc1  REMOVED  0  0  0"]), [("ayna", "DEGRADED", -1, False, [("/dev/sdc1", "REMOVED", 0, "")])]),
                ("hata veren diskler, iki havuz", havuz("a", "ONLINE", ["  /dev/disk/by-id/ata-yeni  ONLINE  1  20  300"]) + "\n" + havuz("b", "DEGRADED", ["  /dev/sdc1  FAULTED  0  0  0  too many errors"], hata="3 data errors, use '-v' for a list"), [("a", "ONLINE", -1, False, [("/dev/disk/by-id/ata-yeni", "ONLINE", 321, "/dev/sdb")]), ("b", "DEGRADED", -1, True, [("/dev/sdc1", "FAULTED", 0, "/dev/sdc")])]),
                ("eşitleme yüzdesi", havuz("ayna", "DEGRADED", ["    replacing-0  DEGRADED  0  0  0", "      /dev/sdc1  ONLINE  0  0  0  (resilvering)"], "resilver in progress since x\n\t1G scanned\n\t1G resilvered, 45.9% done, 00:10:00 to go"), [("ayna", "DEGRADED", 45, False, [])])):
            setup(zdurum=metin)
            check("ZFS: " + ad_, beklenen, [(h["name"], h["state"], h["resilver"], h["lost"], [tuple(x[k] for k in ("path", "state", "errors", "disk")) for x in h["bad"]]) for h in havuzlar()])
        setup(zdurumsuz=True)
        check("ZFS okunamazsa null, okuma sürer", None, havuzlar())
        KAYIP = ["  mirror-0  DEGRADED  0  0  0", "    /dev/sdc1  ONLINE  0  0  0", "    1234567890  UNAVAIL  0  0  0  was /dev/sdb1"]

        def bozuk(satirlar=KAYIP, durum="DEGRADED", tarama="none requested", **kw):
            setup(zdurum=havuz("ayna", durum, satirlar, tarama), **kw)
            o = json.loads(run("oku")[1])
            (b / "cagri").write_text("")
            return o["pools"][0], "havuz=ayna eski=%s disk=/dev/sdb kimlik=%s" % ((o["pools"][0]["bad"] or [{"guid": "1"}])[-1]["guid"], next(d["id"] for d in o["hostDisks"] if d["path"] == "/dev/sdb"))
        h, D = bozuk()
        check("sorunlu diskin numarası, gereken boyut", (100 * GIB, False, True), (h["need"], h["root"], h["bad"][0]["guid"].startswith("90")))
        check("disk değiştirme kalıcı adla başlar", (0, ["zpool replace ayna %s /dev/disk/by-id/ata-yeni" % h["bad"][0]["guid"]], True), (lambda x: (x[0], degistirdi(), "eşitleme başladı" in x[1]) if x[0] == 0 else x)(run("diskdegistir", ayar=D)))
        for ad_, kw, degisim, aranan in (("sağlam havuz", {"satirlar": KAYIP[:2], "durum": "ONLINE"}, None, "artık yok"), ("başka havuz", {}, ("havuz=ayna", "havuz=rpool"), "artık yok"), ("sağlam diskin numarası", {}, ("eski=90", "eski=80"), "artık yok"), ("numarasız", {}, ("eski=", "x="), "anlaşılamadı"),
                                         ("eşitleme sürüyor", {"tarama": "resilver in progress since x"}, None, "eşitleniyor"), ("ulaşılamayan havuz", {"durum": "SUSPENDED"}, None, "ulaşılamıyor"), ("disk kimliği değişmiş", {}, ("kimlik=", "kimlik=0"), "değişmiş"), ("dolu disk", {"zpool": "baska\t1G\n\t/dev/sdb1\t1G\n"}, None, "boş değil"),
                                         ("yedek disk", {"satirlar": [*KAYIP[:2], "spares", "  /dev/sda9  UNAVAIL"]}, ("eski= ", "eski=1 "), "artık yok"), ("numaralar eşleşmiyor", {"zfazla": "\nx"}, ("eski=1234567890", "eski=1"), "artık yok"), ("okunamıyor", {}, "zdurumsuz", "okunamadı")):
            _, A = bozuk(**kw)
            if degisim == "zdurumsuz":
                degis(zdurumsuz=True)
            elif degisim:
                A = A.replace(*degisim)
            red("disk değiştirme: " + ad_, "diskdegistir", aranan, ayar=A)
        (b / "proc/mounts").write_text("ayna/ROOT/pve-1 / zfs rw 0 0\n")
        h, A = bozuk()
        check("açılış havuzu tanınır", True, h["root"])
        red("disk değiştirme: açılış havuzu", "diskdegistir", "açılış havuzu", ayar=A)
        (b / "proc/mounts").unlink()
        _, A = bozuk()
        g = state()["diskler"]
        g[1]["size"] = 931 * GIB
        g[2]["size"] = 931 * GIB + 16 * 1024 ** 2 + 1
        degis(diskler=g)
        red("disk değiştirme: küçük disk", "diskdegistir", "küçük", ayar=A)
        for h_, beklenen in (("once", (1, True, False)), ("yarida", (3, True, True))):
            _, A = bozuk(degismez=h_)
            check("disk değiştirme ZFS'te düşerse: " + h_, beklenen, (lambda x: (x[0], "havuz olduğu gibi duruyor: cannot replace: device is too small" in x[2], "önce sıfırlayın" in x[2]))(run("diskdegistir", ayar=A)))

        print("-- depoyu diskiyle silme")
        DEPOLAR = {"ext4": {"type": "dir", "path": "/mnt/pve/yedek-1"}, "lvm": {"type": "lvmthin", "vgname": "yedek-1", "thinpool": "yedek-1"}, "zfs": {"type": "zfspool", "pool": "yedek-1"}}
        YB = [{"volid": "yedek-1:backup/a", "content": "backup"}, {"volid": "yedek-1:iso/x.iso", "content": "iso"}]
        birim2 = b / "etc/systemd/system/mnt-pve-yedek\\x2d1.mount"

        def yedekli(tur, ek=(), **kw):
            birim2.write_text("[Mount]\nWhat=/dev/disk/by-uuid/u-1\nWhere=/mnt/pve/yedek-1\n") if tur == "ext4" else birim2.unlink(missing_ok=True)
            setup(**{"icerik": YB, **({"pvs": [["/dev/sda3", "pve"], ["/dev/sdc", "yedek-1"]], "lvs": "  yedek-1,\n"} if tur == "lvm" else {"zfs": "yedek-1\n", "zpool": "rpool\t1G\n\t/dev/sda3\t1G\nyedek-1\t9G\n\t/dev/sdc1\t9G\n"} if tur == "zfs" else {}), **kw})
            degis(ayarlar=[*state()["ayarlar"], *ek, {"storage": "yedek-1", "content": "backup", **DEPOLAR[tur]}], depo=[*state()["depo"], {"storage": "yedek-1", "type": "x", "active": 1, "content": "backup", "avail": GIB, "total": GIB}])
        YOK = "ad=yedek-1 yedek=1"
        for tur, komut in (("ext4", "directory/yedek-1"), ("lvm", "lvmthin/yedek-1 --volume-group yedek-1"), ("zfs", "zfs/yedek-1")):
            yedekli(tur)
            check("silinebilen depo diskini gösterir: " + tur, {"yedek-1": ["/dev/sdc"]}, {s["name"]: s["disks"] for s in json.loads(run("oku")[1])["storages"] if s["disks"]})
            (b / "cagri").write_text("")
            check("depo diskiyle silinir: " + tur, (0, ["pvesh delete /nodes/pve/disks/" + komut + " --cleanup-config 1 --cleanup-disks 1"], True), (lambda x: (x[0], degistirdi(), "Artık boş: /dev/sdc" in x[1]) if x[0] == 0 else x)(run("depoyoket", ayar=YOK)))
        V = [{"volid": "yedek-1:vm-7-disk-0", "content": "images"}]
        for ad_, tur, kw, ayar_, aranan in (("sahipsiz makine diski", "ext4", {"icerik": YB + V}, YOK, "makine diski duruyor (yedek-1:vm-7-disk-0)"), ("LVM'de kalan disk", "lvm", {"lvs": "  yedek-1,\n  vm-9-disk-0,yedek-1\n"}, YOK, "makine diski"), ("ZFS'te kalan disk", "zfs", {"zfs": "yedek-1\nyedek-1/vm-9-disk-0\n"}, YOK, "makine diski"),
                                            ("LVM'de başka bölüm", "lvm", {"lvs": "  root,\n  yedek-1,\n"}, YOK, "tek başına"), ("ZFS'te başka veri", "zfs", {"zfs": "yedek-1\nyedek-1/ROOT\n"}, YOK, "tek başına"), ("LVM okunamaz", "lvm", {"bozuk": ["lvs"]}, YOK, "LVM bilgisi"), ("ZFS okunamaz", "zfs", {"bozuk": ["zfs"]}, YOK, "ZFS bilgisi"),
                                            ("korumalı yedek", "ext4", {"icerik": [{**YB[0], "protected": 1}]}, YOK, "korumalı"), ("yeni yedek gelmiş", "ext4", {"icerik": YB + [{"volid": "yedek-1:backup/b", "content": "backup"}]}, YOK, "şimdi 2 yedek"), ("sayısız istek", "ext4", {}, "ad=yedek-1", "şimdi 1 yedek"),
                                            ("zamanlanmış yedek", "ext4", {"zaman": [{"id": "x", "storage": "yedek-1", "schedule": "01:00"}]}, YOK, "zamanlanmış"), ("süren iş", "ext4", {"suren": [{"type": "vzdump", "id": "1"}]}, YOK, "süren iş"), ("aynı diskte başka depo", "ext4", {"ek": [{"storage": "iki", "type": "dir", "path": "/mnt/pve/yedek-1/iki"}]}, YOK, "iki deposu"),
                                            ("aynı havuzda başka depo", "zfs", {"ek": [{"storage": "iki", "type": "zfspool", "pool": "yedek-1/x"}]}, YOK, "iki deposu"), ("aynı grupta başka depo", "lvm", {"ek": [{"storage": "iki", "type": "lvm", "vgname": "yedek-1"}]}, YOK, "iki deposu"), ("ZFS klasöründe başka depo", "zfs", {"ek": [{"storage": "iki", "type": "dir", "path": "/yedek-1/k"}]}, YOK, "iki deposu"),
                                            ("sistem deposu", "ext4", {}, "ad=local yedek=0", "zamanlanmış"), ("sistem LVM'i", "ext4", {"ek": [{"storage": "bos-lvm", "type": "lvmthin", "vgname": "pve", "thinpool": "data"}]}, "ad=bos-lvm yedek=0", "etkin değil"), ("etkin olmayan depo", "ext4", {}, "ad=nfs yedek=0", "etkin değil")):
            yedekli(tur, **kw)
            red("depo silme: " + ad_, "depoyoket", aranan, ayar=ayar_)
        yedekli("ext4")
        degis(depo=[*state()["depo"], {"storage": "bos-lvm", "type": "lvmthin", "active": 1, "content": "images"}], ayarlar=[{"storage": "bos-lvm", "type": "lvmthin", "vgname": "pve", "thinpool": "data"}, *state()["ayarlar"]])
        red("depo silme: sistemin paylaştığı LVM", "depoyoket", "tek başına", ayar="ad=bos-lvm yedek=0")
        L102.write_text("mp0: /mnt/pve/yedek-1/film,mp=/film\n")
        yedekli("ext4")
        red("depo silme: container klasörü bağlamış", "depoyoket", "102 numaralı makine", ayar=YOK)
        L102.write_text("#/mnt/pve/yedek-1\nmp0: /mnt/pve/yedek-10,mp=/film\n")
        yedekli("ext4", yokolmaz=True)
        check("depo silme: Proxmox silemezse depo durur", (1, True), (lambda x: (x[0], "target is busy. Depo duruyor" in x[2]))(run("depoyoket", ayar=YOK)))
        yedekli("ext4", diskdolu=True)
        check("depo silme: disk boşalmazsa yarım kalır", (3, True), (lambda x: (x[0], "Depo kaydı silindi, disk dolu" in x[2]))(run("depoyoket", ayar=YOK)))
        birim2.unlink()
        L102.write_text(eski102)
        setup(zpool="yedek-1\t9G\n\t/dev/sdc1\t9G\n", ayarlar=[{"storage": "z", "type": "zfspool", "pool": "yedek-1/x"}])
        red("deposu duran ZFS diski sıfırlanmaz", "disksifirla", "z deposu", ayar=Z)
        setup(bozuk=["pvs"])
        red("LVM okunamazsa dokunulmaz", "disksifirla", "LVM bilgisi", ayar=Z)
        setup(guncelleniyor=True)
        red("güncelleme sürerken dokunulmaz", "disksifirla", "güncelleme sürüyor", ayar=Z)
        for satir in ("scsi1: /dev/disk/by-id/ata-yeni,size=931G", "scsi1: /dev/sdb1", "[ilk]\nvirtio3: file=/dev/sdb,cache=none"):
            Q101.write_text("cores: 2\n" + satir + "\n")
            setup()
            red("makinenin doğrudan kullandığı disk: " + satir[:30], "diskhazirla", "101 numaralı makine", ayar=H)
        Q101.write_text("#/dev/sdb\ncores: 2\n")
        setup()
        check("açıklamadaki yol engel değildir", 0, run("diskhazirla", ayar=H)[0])
        (b / "proc/sys/kernel/random").mkdir(parents=True, exist_ok=True)
        (b / "proc/sys/kernel/random/boot_id").write_text("yeni-acilis\n")
        setup()
        red("yeniden başlayan sunucuda liste yeniden okunur", "disksifirla", "değişmiş", ayar=Z)
        (b / "proc/sys/kernel/random/boot_id").unlink()
        setup()
        check("güncellemeler", [{"name": "pve-manager", "from": "9.1.1", "to": "9.1.2"}, {"name": "yeni", "from": "", "to": "1"}], json.loads(run("oku")[1])["updates"])
        setup(durumsuz=True)
        check("güncelleme listesi alınamazsa null", None, json.loads(run("oku")[1])["updates"])
        Q101.write_text(eski101)

        print("-- kopya")
        yaz()
        red("açık konuk", "kopyala", "Önce kapatın", ayar="ad=web2", depo="local-lvm", **ISTEK_VM)
        rc, ekran, c = dene("kopyala", ayar="ad=dns2", depo="local-lvm", **ISTEK_CT)
        check("KeyLab'ın kurmadığı container: kopyalanır, DHCP'ye geçer, içi değişmez", (0, "pct clone 102 105 --hostname dns2 --full 1 --storage local-lvm", 2, True, True), (rc, c[0], len(c), c[-1].endswith(",ip=dhcp"), "UYARI" in ekran) if rc == 0 else (rc, ekran))
        for ad, kw, aranan in (("adsız", {"ayar": ""}, "Ad küçük"), ("bozuk ad", {"ayar": "ad=-x"}, "Ad küçük"), ("var olan ad", {"ayar": "ad=eski"}, "zaten var"), ("uymayan depo", {"depo": "local"}, "CT diski")):
            yaz()
            red("kopya " + ad, "kopyala", aranan, **{"ayar": "ad=x2", "depo": "local-lvm", **ISTEK_CT, **kw})

        def vm_kopya(**kw):
            kurulu()
            s = state()
            s["vm"]["200"] = s["vm"].pop("105")
            s["vm"]["200"].update({"ide2": "none,media=cdrom", "ide3": "none,media=cdrom", "net0": "virtio=BC:24:11:AA:00:01,bridge=vmbr0", "net1": "virtio=BC:24:11:AA:00:02,bridge=vmbr0"})
            degis(**s, **kw)
            return dene("kopyala", ayar="ad=web2", depo="local-lvm", konuk="vm 200 web1")
        rc, ekran, c = vm_kopya()
        y = state()["vm"]["105"]
        check("KeyLab VM'i: kimlik ağ kesikken yenilenir, kapalı ve bağlı bırakılır", (0, True, "virtio=BC:24:11:FF:00:00,bridge=vmbr0,link_down=1 | web2 bc:24:11:aa:00:01=bc:24:11:ff:00:00 bc:24:11:aa:00:02=bc:24:11:ff:00:01", "virtio=BC:24:11:FF:00:00,bridge=vmbr0", "stopped"), (rc, "yenilendi" in ekran, (b / "betik").read_text(), y["net0"], y["status"]) if rc == 0 else (rc, ekran))
        check("kopyanın aslına dokunulmaz", [], [x for x in c if re.search(r"(set|start|stop|shutdown) 200\b", x)])
        rc, ekran, c = vm_kopya(kimlikrc=1)
        y = state()["vm"]["105"]
        check("kimlik yenilenemezse işlem düşer, kapatır, ağı geri bağlar", (3, True, "stopped", "virtio=BC:24:11:FF:00:00,bridge=vmbr0"), (rc, "web2 (105) açıldı ama" in ekran, y["status"], y["net0"]))
        kurulu()
        etiket = state()["vm"]["105"]["tags"]

        def vm_geri(ek={}, **kw):
            setup(yedekkonuk={"tags": etiket, "kurulu": True, "net0": "virtio=BC:24:11:FF:00:00,bridge=vmbr0", **ek}, **kw)
            return dene("yedekac", yedek=YV, depo="local-lvm")
        YV = next(y["vol"] for y in json.loads(run("oku")[1])["backups"] if y["kind"] == "vm" and y["guest"] == "101" and y["vol"].startswith("local:"))
        rc, ekran, c = vm_geri()
        check("aslı duran VM yedeği: kimlik ve MAC yenilenir", (0, True, "virtio=BC:24:11:FF:00:00,bridge=vmbr0,link_down=1 | eski-105 bc:24:11:aa:00:01=bc:24:11:ff:00:00", "stopped", "virtio=BC:24:11:FF:00:00,bridge=vmbr0"),
              (rc, "yenilendi" in ekran, (b / "betik").read_text(), state()["vm"]["105"]["status"], state()["vm"]["105"]["net0"]) if rc == 0 else (rc, ekran))
        for ad, ek, kw in (("KeyLab'ın kurmadığı", {"tags": ""}, {}), ("kurulumu yarım", {"ide3": "local:iso/keylab-ayar-101.iso,media=cdrom"}, {}), ("ayarı okunamayan", {}, {"ayarsiz": True})):
            rc, ekran, c = vm_geri(ek, **kw)
            check("geri yüklenen %s VM açılmaz, uyarılır" % ad, (0, True, []), (rc, "UYARI: aslı durduğu" in ekran, [x for x in c if x.startswith("qm start")]))
        yaz()
        degis(depo=[{"storage": "yalniz-vm", "active": 1, "content": "vm-vol"}, {"storage": "yalniz-ct", "active": 1, "content": "backup,ct-vol"}])
        check("yalnız bir disk türüne ayrılmış depo tanınır", (0, True, True), (lambda r, ct: (ct[0], "CT diski" in r[1], "pct clone" in ct[2][0]))(dene("kopyala", ayar="ad=x3", depo="yalniz-vm", **ISTEK_CT), dene("kopyala", ayar="ad=x3", depo="yalniz-ct", **ISTEK_CT)))
        kurulu()
        red("kurulumu bitmemiş", "kopyala", "tamamlayın", ayar="ad=web2", depo="local-lvm")
        check("kimlik betiği geçerli sh", 0, subprocess.run(["/bin/sh", "-n"], input=re.search(r'KIMLIK = r"""(.*?)"""', SCRIPT, re.S).group(1), text=True).returncode)

        print("-- zamanlanmış yedek")
        Z = "gun=her saat=03:00 sakla=7 konuk=hepsi"
        setup()
        rc, ekran, _ = dene("zamanekle", zaman=Z, depo="local")
        z = state()["zaman"][-1]
        check("her gün, hepsi", (0, "keylab-1", "03:00", "1", None, "keep-last=7", "local"), (rc, z["id"], z["schedule"], z.get("all"), z.get("vmid"), z["prune-backups"], z["storage"]) if rc == 0 else (rc, ekran))
        check("günler ve konuklar; kimlik çakışmaz", (0, ("keylab-2", "mon,wed 23:30", "101,102")), (run("zamanekle", zaman="gun=mon,wed saat=23:30 sakla=3 konuk=101,102", depo="local")[0], (lambda z: (z["id"], z["schedule"], z.get("vmid")))(state()["zaman"][-1])))
        check("eklenen okunur", [("keylab-1", True, True, [], 7), ("keylab-2", True, False, ["101", "102"], 3)], [(x["id"], x["on"], x["all"], x["guests"], x["keep"]) for x in json.loads(run("oku")[1])["schedules"][1:]])
        for acik in ("0", "1"):
            check("duraklatma/sürdürme " + acik, (0, [f"pvesh set /cluster/backup/keylab-1 --enabled {acik}"], acik == "1"), (lambda x: (x[0], x[2][-1:], next(z["on"] for z in json.loads(run("oku")[1])["schedules"] if z["id"] == "keylab-1")))(dene("zamanac", zaman="keylab-1", ayar="acik=" + acik)))
        for x, y in (("backup-1", "acik=0"), ("keylab-9", "acik=0"), ("keylab-1", "acik=2"), ("keylab-1", ""), ("keylab-1", "acik=0 all=1")):
            check(f"duraklatma reddi: {x} {y!r}", 1, run("zamanac", zaman=x, ayar=y)[0])
        check("silinir", (0, ["backup-1", "keylab-2"]), (run("zamansil", zaman="keylab-1")[0], [x["id"] for x in state()["zaman"]]))
        for x in ("backup-1", "keylab-9", "", "keylab-2/../x"):
            check(f"silme reddi: {x!r}", (1, 2), (run("zamansil", zaman=x)[0], len(state()["zaman"])))
        for eski, yeni in (("her", "pzt"), ("her", "mon,mon"), ("her", "her,mon"), ("03:00", "24:00"), ("03:00", "3:00"), ("=7", "=0"), ("hepsi", "999"), ("hepsi", "101,101"), ("hepsi", "--all"), (" sakla=7", "")):
            setup()
            rc, _, err = run("zamanekle", zaman=Z.replace(eski, yeni), depo="local")
            check(f"zaman reddi: {eski} → {yeni}", (1, 1, True), (rc, len(state()["zaman"]), "Traceback" not in err))
        setup()
        check("yedek tutmayan depo", 1, run("zamanekle", zaman=Z, depo="local-lvm")[0])
        Q101.write_text(eski101)
        L102.write_text(eski102)

    if KISIM in ("", "sunucu"):
        print("-- sunucuyu güncelleme")
        for d in ("boot", "etc/kernel", "proc/sys/kernel", "var/log", "var/lib"):
            (b / d).mkdir(parents=True, exist_ok=True)
        (b / "proc/sys/kernel/osrelease").write_text("7.0.9-36-pve\n")
        cekirdek = lambda *l: [f.unlink() for f in (b / "boot").iterdir()] and None or [(b / "boot" / ("vmlinuz-" + x)).touch() for x in l]  # noqa: E731
        sonuc, kayit, liste = b / "var/lib/keylab-proxmox/guncelleme", b / "var/log/keylab-guncelleme.log", b / "var/lib/keylab-proxmox/acilacak.json"
        okunan = lambda *k: (lambda o: [o[x] for x in k])(json.loads(run("oku")[1]))  # noqa: E731
        PAKET = ["pve-manager", "proxmox-kernel-7.0"]
        setup(paket=PAKET, kalkan=["eskilib"])
        check("okuma: kaldırılacak paket, güncelleme yok, yeni çekirdek yok; hiçbir şey değişmez", ([["eskilib"], None, "", []], []), (okunan("updateRemoves", "update", "newKernel", "reopen"), degistirdi()))
        cekirdek("7.0.9-36-pve", "7.0.9-37-pve", "7.0.14-2-pve", "9.9.9-debian")
        check("yeni çekirdek sayıyla karşılaştırılır", ["7.0.14-2-pve"], okunan("newKernel"))
        (b / "etc/kernel/proxmox-boot-pin").touch()
        check("sabitlenmiş çekirdekte uyarı yok", [""], okunan("newKernel"))
        (b / "etc/kernel/proxmox-boot-pin").unlink()
        setup(paket=PAKET)
        rc, out, err = run("sunucuguncelle", ayar="kaldir=yok")
        check("güncelleme: önce liste, sonra ayrı birimde kurulum", (0, "", True, True), (rc, err, [c.split()[0] for c in degistirdi()] == ["apt-get", "systemd-run", "apt-get"], "--unit=keylab-guncelleme" in calls() and "--force-confold dist-upgrade" in calls()))
        check("korunan ayar dosyası ve yeni çekirdek yazılır", (True, True, True), ("2 paket" in out, "/etc/ssh/sshd_config" in out and ".dpkg-dist" in out, "7.0.14-2-pve" in out))
        check("soru sorulmayacak ortamda kurulur; kayıt yalnız root'a açık", (True, 0o600, 0o600), ("noninteractive" in kayit.read_text(), kayit.stat().st_mode & 0o777, sonuc.stat().st_mode & 0o777))
        check("okuma sonucu gösterir", [True, False, ["/etc/ssh/sshd_config"], []], (lambda g: [g["ok"], g["running"], g["kept"], g["log"]])(okunan("update")[0]))
        (b / "cagri").write_text("")
        rc, out, err = run("sunucuguncelle", ayar="kaldir=yok")
        check("güncelse kurulum başlamaz, son sonuç durur", (0, True, False, True), (rc, "güncel" in out, "systemd-run" in calls(), sonuc.exists()))
        setup(paket=PAKET, kurhata=1)
        rc, out, err = run("sunucuguncelle", ayar="kaldir=yok")
        check("yarıda kalırsa neden ve kayıt yeri yazılır", (3, True, True), (rc, "E: Sub-process" in err, "/var/log/keylab-guncelleme.log" in err))
        check("okuma son satırları verir", [False, True], (lambda g: [g["ok"], any("E: Sub-process" in x for x in g["log"])])(okunan("update")[0]))
        setup(guncelleniyor=1)
        check("süren güncelleme okunur, ikincisi başlamaz", (True, 1, True, []), (okunan("update")[0]["running"],) + (lambda x: (x[0], "sürüyor" in x[2]))(run("sunucuguncelle", ayar="kaldir=yok")) + (degistirdi(),))
        for ad, kw, ayar, aranan in (("depo alınamıyor", {"depohata": "https://enterprise.proxmox.com/x"}, "kaldir=yok", "No-Subscription"), ("başka depo", {"depohata": "https://ornek.test/x"}, "kaldir=yok", "ornek.test"), ("onaysız kaldırma", {"kalkan": ["a", "c"]}, "kaldir=a,b", "kaldırır: c."), ("proxmox-ve kaldırma", {"kalkan": ["proxmox-ve"]}, "kaldir=proxmox-ve", "kendisini"),
                                     ("süren yedek", {"suren": [{"type": "vzdump", "id": "101", "status": "RUNNING"}]}, "kaldir=yok", "vzdump 101"), ("istek boş", {}, "", "anlaşılamadı"), ("istek bozuk", {}, "kaldir=$(x)", "anlaşılamadı"), ("fazla alan", {}, "kaldir=yok x=1", "anlaşılamadı")):
            setup(paket=PAKET, **kw)
            check(f"{ad}: hiçbir şey kurulmaz", (1, True, False), (lambda x: (x[0], aranan in x[2], "systemd-run" in calls()))(run("sunucuguncelle", ayar=ayar)))
        setup(paket=PAKET, birimhata=1)
        check("birim açılamazsa başarı denmez", (1, True), (lambda x: (x[0], "başlatılamadı" in x[2]))(run("sunucuguncelle", ayar="kaldir=yok")))
        setup(paket=PAKET, kalkan=["a"], suren=[{"type": "vncproxy", "id": "101"}, {"type": "vzdump", "id": "1", "status": "OK", "endtime": 5}])
        check("onaylanan kaldırma, açık konsol ve bitmiş iş engel değil", 0, run("sunucuguncelle", ayar="kaldir=a")[0])

        print("-- sunucuyu yeniden başlatma")
        durumlar = lambda: {n: v["status"] for k in ("vm", "ct") for n, v in state()[k].items() if not v.get("template")}  # noqa: E731
        IKI = {"vm": {"101": {"status": "running", "name": "eski"}, "103": {"status": "stopped", "name": "kapali"}}, "ct": {"102": {"status": "running", "name": "dns"}}}
        setup(**IKI)
        rc, out, err = run("sunucukapat")
        check("açıklar yazılır ve zorlanmadan kapatılır", (0, {"101": "stopped", "102": "stopped", "103": "stopped"}, True, [["vm", "101", "eski"], ["ct", "102", "dns"]], 0o600), (rc, durumlar(), "--force-stop 0" in calls(), json.loads(liste.read_text())["konuk"], liste.stat().st_mode & 0o777) if rc == 0 else (rc, err))
        check("okuma yarıda kalanı gösterir", [[{"kind": "vm", "id": "101", "name": "eski"}, {"kind": "ct", "id": "102", "name": "dns"}]], okunan("reopen"))
        check("yalnız önceden açık olanlar açılır, kayıt silinir", (0, {"101": "running", "102": "running", "103": "stopped"}, False, True), (lambda x: (x[0], durumlar(), liste.exists(), "eski (101), dns (102)" in x[1]))(run("sunucuac")))
        check("ikinci kez: yapılacak yok", (0, True), (lambda x: (x[0], "zaten açık" in x[1]))(run("sunucuac")))
        setup(**IKI)
        run("sunucukapat")
        s = state()
        s["vm"]["101"]["name"], s["ct"]["102"]["status"] = "baska", "running"
        degis(**s)
        check("adı değişen konuk açılmaz, açık olana dokunulmaz", (0, "stopped", False), (lambda x: (x[0], durumlar()["101"], "startall" in calls()))(run("sunucuac")))
        setup(**IKI)
        run("sunucukapat")
        liste.write_text(json.dumps({**json.loads(liste.read_text()), "zaman": int(time.time()) - 90000}))
        check("eski kayıt sayılmaz", [[]], okunan("reopen"))
        setup(**IKI, acilmaz=["102"])
        run("sunucukapat")
        check("açılmayan söylenir", (3, True, "running"), (lambda x: (x[0], "açılmayan: dns (102)" in x[2], durumlar()["101"]))(run("sunucuac")))
        setup(**IKI, kapanmaz=["101"])
        check("biri kapanmazsa kapananlar geri açılır, kayıt kalmaz", (1, True, {"101": "running", "102": "running", "103": "stopped"}, False), (lambda x: (x[0], "eski (101) kapanmadı; sunucu yeniden başlatılmadı, kapananlar yeniden açıldı." in x[2], durumlar(), liste.exists()))(run("sunucukapat")))
        setup(**IKI, kapanmaz=["101"], acilmaz=["102"])
        check("geri açılmayan da söylenir", (1, True), (lambda x: (x[0], "Yeniden açılmayan: dns (102)." in x[2]))(run("sunucukapat")))
        for ad, kw, aranan in (("yedek sürüyor", {"suren": [{"type": "vzdump", "id": "101"}]}, "vzdump 101"), ("güncelleme sürüyor", {"guncelleniyor": 1}, "sürüyor"), ("yarım paket", {"yarimpaket": "x bozuk"}, "Yarım kalmış")):
            setup(**IKI, **kw)
            check(f"{ad}: hiçbir konuk kapatılmaz", (1, True, [], False), (lambda x: (x[0], aranan in x[2], degistirdi(), liste.exists()))(run("sunucukapat")))
        setup(**IKI)
        (b / "etc/pve/corosync.conf").touch()
        check("kümede yeniden başlatılmaz", (1, True, []), (lambda x: (x[0], "küme" in x[2], degistirdi()))(run("sunucukapat")))
        setup()
        run("kur")
        (b / "cagri").write_text("")
        check("kurulum sürerken yeniden başlatılmaz", (1, True, []), (lambda x: (x[0], "web1 (105) kuruluyor" in x[2], [c for c in degistirdi() if c.startswith("pvesh create")]))(run("sunucukapat")))
        setup(vm={}, ct={})
        check("açık konuk yoksa kapatma komutu gitmez", (0, []), (run("sunucukapat")[0], degistirdi()))
        liste.unlink()

    if KISIM in ("", "playbook"):
        print("-- playbook (gerçek Ansible, sahte terminal)")
        (b / "env.yml").write_text("all: {children: {proxmox: {hosts: {pve: {ansible_connection: local, ansible_become: false, ansible_python_interpreter: '%s'}}}}}\n" % sys.executable)

        def oyna(ad, girdi, **vs):
            """girdi: parola istemine yazılacak satırlar; dönüş (çıkış kodu, ekran)."""
            (b / "vars.json").write_text(json.dumps({"proxmox_scan_dir": str(b / "tarama"), **vs}))
            pid, fd = pty.fork()
            if pid == 0:
                os.chdir(ROOT)
                os.environ.update({**env, "PATH": f"{b / 'bin'}:{os.environ['PATH']}", "ANSIBLE_CONFIG": str(ROOT / "ansible.cfg"), "ANSIBLE_LOCAL_TEMP": str(b / "at"), "ANSIBLE_REMOTE_TEMP": str(b / "rt"), "ANSIBLE_NOCOLOR": "1"})
                os.execvp("ansible-playbook", ["ansible-playbook", "-vvv", "-i", str(b / "env.yml"), "-e", "@" + str(b / "vars.json"), "playbooks/" + ad])
            ekran, girdi, kac, son = "", list(girdi), len(girdi), time.monotonic() + 120
            while time.monotonic() < son:
                if select.select([fd], [], [], 0.5)[0]:
                    try:
                        d = os.read(fd, 65536)
                    except OSError:
                        break
                    if not d:
                        break
                    ekran += d.decode("utf-8", "replace")
                    if girdi and ekran.count("görünmez): ") > (kac - len(girdi)):
                        os.write(fd, (girdi.pop(0) + "\n").encode())
            return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), ekran

        (b / "ubuntu/26.04").mkdir(parents=True, exist_ok=True)
        (b / "ubuntu/26.04/SHA256SUMS").write_text("a" * 64 + " *ubuntu-26.04.1-live-server-amd64.iso\n")
        setup()
        rc, ekran = oyna("vm-olustur.yml", [PAROLA, PAROLA], proxmox_vm_spec=SPEC, proxmox_vm_key=PUB)
        check("oluşturma: sonuç satırı", (0, True), (rc, "SSHPOCKET_RESULT proxmox.vm_create konuk=3 calisan=2 tamamlanacak=0" in ekran) if rc == 0 else (rc, ekran[-1500:]))
        check("parola olduğu gibi ulaşır, -vvv çıktısında görünmez", (PAROLA + "\n", False, False), ((b / "openssl").read_text(), "Gizli'" in ekran, OZET in ekran))
        f = b / "tarama/pve/proxmox.json"
        check("liste bu bilgisayarda 0600", (0o600, 1, ["101", "102", "105"]), (lambda o: (f.stat().st_mode & 0o777, o["schema"], [g["id"] for g in o["guests"]]))(json.loads(f.read_text())))
        setup()
        rc, ekran = oyna("ct-olustur.yml", [PAROLA, PAROLA], proxmox_ct_spec=CT, proxmox_vm_key=PUB)
        check("container oluşturma: sonuç satırı, parola ekranda yok", (0, True, False), (rc, "SSHPOCKET_RESULT proxmox.ct_create konuk=3" in ekran, PAROLA in ekran or OZET in ekran) if rc == 0 else (rc, ekran[-1500:]))
        setup()
        rc, ekran = oyna("depo-ekle-smb.yml", [PAROLA], proxmox_setting="tur=smb ad=nas sunucu=192.0.2.9 paylasim=yedek kullanici=ayse icerik=backup")
        check("SMB deposu: parola olduğu gibi ulaşır, ekranda yok", (0, True, PAROLA + "\n", False), (rc, "SSHPOCKET_RESULT proxmox.storage_add_smb konuk=2" in ekran, (b / "smbparola").read_text(), "Gizli'" in ekran) if rc == 0 else (rc, ekran[-1500:]))
        setup(iso=[])
        rc, ekran = oyna("vm-olustur.yml", [], proxmox_vm_spec=SPEC, proxmox_vm_key=PUB)
        check("denetim geçmezse parola sorulmaz ve neden görünür", (True, False, True), (rc not in (0, None), "görünmez): " in ekran, "Hiçbir şey yapılmadı: Ubuntu Server ISO'su bulunamadı" in ekran))
        kurulu(vmx={"status": "running", "ide2": "none,media=cdrom", "ide3": "none,media=cdrom"}, baglarc=1)
        rc, ekran = oyna("disk-ekle.yml", [], proxmox_guest="vm 105 web1", proxmox_size="disk=5", proxmox_store="local-lvm", proxmox_setting="yol=/mnt/veri")
        check("yarım kalan iş: işlem düşer, neden görünür, yeni hâli yine okunur", (True, True, True), (rc not in (0, None), "Yarım kaldı: web1 (105)" in ekran, "SSHPOCKET_RESULT proxmox.disk_add konuk=3" in ekran))
        (b / "var/log").mkdir(parents=True, exist_ok=True)
        setup(paket=["a"])
        rc, ekran = oyna("sunucu-guncelle.yml", [], proxmox_setting="kaldir=yok")
        check("sunucu güncelleme: sonuç satırı", (0, True, True), (rc, "1 paket kuruluyor" in ekran, "SSHPOCKET_RESULT proxmox.host_update konuk=2" in ekran) if rc == 0 else (rc, ekran[-1500:]))
        rc, ekran = oyna("sunucu-baslat.yml", [])                                   # ansible yerel bağlantıda bilgisayarı yeniden başlatmayı reddeder
        check("sunucu geri gelmezse işlem düşer, neden yazılır, kapatılanlar okunur", (True, True, True, ["101"]), (rc not in (0, None), "Sunucu yeniden başlatılamadı ya da 20 dakikada geri gelmedi" in ekran, "SSHPOCKET_RESULT proxmox.host_reboot konuk=2 calisan=0" in ekran, [g["id"] for g in json.loads(f.read_text())["reopen"]]))
        rc, ekran = oyna("sunucu-ac.yml", [])
        check("sonradan açma: sonuç satırı", (0, True), (rc, "SSHPOCKET_RESULT proxmox.host_resume konuk=2 calisan=1" in ekran) if rc == 0 else (rc, ekran[-1500:]))
        kurulu()
        rc, ekran = oyna("vm-tamamla.yml", [], proxmox_guest="vm 105 web1")
        check("tamamlama: sonuç satırı", (0, True), (rc, "SSHPOCKET_RESULT proxmox.vm_finish konuk=3 calisan=2 tamamlanacak=0" in ekran))

        for k in ("sdb", "sdc"):
            (b / "dev" / k).touch()
        degis(zdurum="  pool: ayna\n state: DEGRADED\n\t  /dev/sdx1  FAULTED  0  0  0\n", zfs="zhavuz\n", zpool="zhavuz\t9G\n\t/dev/sdb\t9G\n", diskdolu=True, ayarlar=[*state()["ayarlar"], {"storage": "zhavuz", "type": "zfspool", "pool": "zhavuz"}], depo=[*state()["depo"], {"storage": "zhavuz", "type": "zfspool", "active": 1, "content": "images"}, {"storage": "hizli", "type": "lvmthin", "active": 1, "content": "images"}])
        degis(vm={**state()["vm"], "101": {**state()["vm"]["101"], "scsi1": "local-lvm:vm-101-disk-1,size=5G"}})
        kimlik = lambda d, seri, model, gb, used: hashlib.sha256(f"|/dev/{d}|{seri}||{model}|{gb * GIB}|{used}".encode()).hexdigest()[:16]  # noqa: E731
        for ad, kw, bekle in (("durum.yml", {}, "proxmox.status konuk=3 calisan=2"), ("guc.yml", {"proxmox_guest": "vm 105 web1", "proxmox_power": "shutdown"}, "proxmox.power konuk=3 calisan=1"), ("snapshot.yml", {"proxmox_guest": "vm 101 eski", "proxmox_snapshot": "yeni"}, "proxmox.snapshot konuk=3"), ("snapshot-don.yml", {"proxmox_guest": "vm 101 eski", "proxmox_snapshot": "ilk"}, "proxmox.snapshot_rollback konuk=3"),
                               ("ayarla.yml", {"proxmox_guest": "vm 101 eski", "proxmox_setting": "acilis=1"}, "proxmox.settings konuk=3"), ("disk-ekle.yml", {"proxmox_guest": "vm 101 eski", "proxmox_size": "disk=5", "proxmox_store": "local-lvm"}, "proxmox.disk_add konuk=3"),
                               ("guc-toplu.yml", {"proxmox_power": "start", "proxmox_setting": "konuk=101:eski"}, "proxmox.power_many konuk=3"), ("disk-buyut.yml", {"proxmox_guest": "vm 101 eski", "proxmox_setting": "disk=scsi1 gb=5 yeni=6"}, "proxmox.disk_grow konuk=3"), ("disk-tasi.yml", {"proxmox_guest": "vm 101 eski", "proxmox_setting": "disk=scsi1 gb=5", "proxmox_store": "hizli"}, "proxmox.disk_move konuk=3"),
                               ("depo-yok-et.yml", {"proxmox_setting": "ad=zhavuz yedek=0"}, "proxmox.storage_destroy konuk=3"), ("disk-degistir.yml", {"proxmox_setting": "havuz=ayna eski=9002 disk=/dev/sdb kimlik=%s" % kimlik("sdb", "S2", "YENI", 931, "")}, "proxmox.pool_disk_replace konuk=3"), ("disk-hazirla.yml", {"proxmox_setting": "disk=/dev/sdb kimlik=%s tur=zfs ad=disk1" % kimlik("sdb", "S2", "YENI", 931, "")}, "proxmox.host_disk_init konuk=3"), ("disk-sifirla.yml", {"proxmox_setting": "disk=/dev/sdc kimlik=%s" % kimlik("sdc", "S3", "ESKI", 100, "ntfs")}, "proxmox.host_disk_wipe konuk=3"),
                               ("ag-ekle.yml", {"proxmox_guest": "vm 105 web1", "proxmox_setting": "ag=vmbr0"}, "proxmox.net_add konuk=3"), ("ag-ayarla.yml", {"proxmox_guest": "vm 105 web1", "proxmox_setting": "kart=net0 mac=BC:24:11:AA:00:01 bagli=0"}, "proxmox.net_set konuk=3"), ("ag-sil.yml", {"proxmox_guest": "vm 105 web1", "proxmox_setting": "kart=net0 mac=BC:24:11:AA:00:01"}, "proxmox.net_delete konuk=3"), ("depo-ekle.yml", {"proxmox_setting": "ad=nas sunucu=192.0.2.9 yol=/yedek icerik=backup"}, "proxmox.storage_add konuk=3"), ("depo-ayarla.yml", {"proxmox_setting": "ad=nas icerik=backup,iso"}, "proxmox.storage_set konuk=3"), ("depo-kaldir.yml", {"proxmox_setting": "ad=nas"}, "proxmox.storage_remove konuk=3"), ("zaman-ekle.yml", {"proxmox_schedule": "gun=her saat=03:00 sakla=7 konuk=hepsi", "proxmox_store": "local"}, "proxmox.backup_schedule konuk=3"), ("zaman-ac.yml", {"proxmox_schedule": "keylab-1", "proxmox_setting": "acik=0"}, "proxmox.backup_schedule_set konuk=3"), ("yedek-koru.yml", {"proxmox_backup": Y101, "proxmox_setting": "koru=1"}, "proxmox.backup_protect konuk=3"), ("yedek-koru.yml", {"proxmox_backup": Y101, "proxmox_setting": "koru=0"}, "proxmox.backup_protect konuk=3"), ("zaman-sil.yml", {"proxmox_schedule": "keylab-1"}, "proxmox.backup_schedule_delete konuk=3"),
                               ("iso-sil.yml", {"proxmox_iso": "local:iso/ubuntu-26.04-live-server-amd64.iso"}, "proxmox.iso_delete konuk=3"), ("snapshot-sil.yml", {"proxmox_guest": "vm 101 eski", "proxmox_snapshot": "ilk"}, "proxmox.snapshot_delete konuk=3"), ("yedek-al.yml", {"proxmox_guest": "vm 101 eski", "proxmox_store": "local"}, "proxmox.backup konuk=3"), ("yedek-sil.yml", {"proxmox_backup": Y101}, "proxmox.backup_delete konuk=3"), ("yedek-ac.yml", {"proxmox_backup": Y777, "proxmox_store": "local-lvm"}, "proxmox.backup_restore konuk=4"),
                               ("boyut.yml", {"proxmox_guest": "vm 101 eski", "proxmox_size": "cekirdek=1"}, "proxmox.resize konuk=4"),
                               ("iso-indir.yml", {"proxmox_iso": "26.04", "proxmox_store": "local"}, "proxmox.iso_download konuk=4"),
                               ("sil.yml", {"proxmox_guest": "vm 105 web1"}, "proxmox.delete konuk=3 calisan=1")):
            rc, ekran = oyna(ad, [], **kw)
            check(f"{ad}: sonuç satırı", (0, True), (rc, "SSHPOCKET_RESULT " + bekle in ekran) if rc == 0 else (rc, ekran[-900:]))

print("TAMAM" if not lib.fails else f"BASARISIZ: {lib.fails}")
sys.exit(1 if lib.fails else 0)
