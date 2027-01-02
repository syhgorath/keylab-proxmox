# Proxmox motoru: konukları (VM, CT) okur, güç durumunu ve boyutunu değiştirir, Ubuntu VM'i ve container açar, kurulumu tamamlar, KeyLab'ın açtığını siler, snapshot ve yedek alır, geri yükler, Ubuntu ISO'su indirir.
# Şema ve kurallar: docs/sema.md. Betik ve isteği (ISTEK, JSON metni) stdin'den gelir: parola ne komut satırında ne günlükte görünür.
import base64
import glob
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

KOK = os.environ.get("MOTOR_ROOT", "")            # yalnız test
ETIKET, VG, GB, SEMA = {"vm": "keylab-vm", "ct": "keylab-ct"}, "sistem", 1024 ** 3, 1
ISO_KAYNAK = os.environ.get("MOTOR_UBUNTU", "https://releases.ubuntu.com")   # ortam değişkeni yalnız testte; ansible çevreyi taşımaz
UZUN = 12 * 3600                                  # yedek ve geri yükleme: büyük disk saatler sürebilir
KOMUT = {"vm": ("qemu", "qm"), "ct": ("lxc", "pct")}        # tür → (API yolu, komut); yeni iş iki türde de buradan geçer
os.environ["LC_ALL"] = "C"
os.umask(0o077)

AD = re.compile(r"[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?")
KULLANICI = re.compile(r"[a-z][a-z0-9_-]{0,31}")
DEPO = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,99}")
KOPRU = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,14}")
ISO = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,99}:iso/[A-Za-z0-9_.+-]{1,200}\.iso")
AYAR_ISO = re.compile(r":iso/keylab-ayar-[0-9]+\.iso$")                            # parola özeti taşır; başka VM'e takılmaz
UBUNTU = re.compile(r"ubuntu-[0-9.]+-live-server-amd64[A-Za-z0-9_.+-]*\.iso")
SABLON = re.compile(r"(?:debian-(?:1[2-9]|[2-9][0-9])|ubuntu-(?:2[2-9]|[3-9][0-9])\.(?:04|10))-standard_[A-Za-z0-9.+~-]{1,60}_amd64\.tar\.(?:zst|gz|xz)")
ANAHTAR = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) ([A-Za-z0-9+/]{40,}={0,3})")
SNAP, SNAP_OZEL = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,39}"), {"current", "pending", "vzdump"}   # Proxmox'un kendi kullandığı adlar
# dosya yedeği (vzdump) ya da Proxmox Backup Server yedeği
YEDEK = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,99}:backup/(?:vzdump-(qemu|lxc)-([1-9][0-9]{2,8})-[0-9]{4}_[0-9]{2}_[0-9]{2}-[0-9]{2}_[0-9]{2}_[0-9]{2}\.(?:vma|tar)(?:\.(?:zst|gz|lzo|bz2))?"
                   r"|(vm|ct)/([1-9][0-9]{2,8})/[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)")
# lvm düzeni: (ad, bağlama noktası); EFI (1) ve /boot (2) sabittir. tek düzeni: EFI (512 MB) + kök.
BOLUM = [("root", "/"), ("var", "/var"), ("log", "/var/log"), ("audit", "/var/log/audit"), ("vartmp", "/var/tmp"), ("home", "/home"), ("swap", "")]
SABIT = 3
RESERVED = {"root", "daemon", "bin", "sys", "sync", "games", "man", "lp", "mail", "news", "uucp", "proxy", "backup", "list", "irc", "nobody", "admin", "sshd", "adm", "sudo"}


class Hata(Exception):
    pass


class Yarim(Hata):
    """İş kısmen yapıldı: yapılan duruyor, kalanını kullanıcı bilmeli."""


def kos(*a, stdin=None, sure=60):
    try:
        p = subprocess.run(list(a), input=stdin, capture_output=True, text=True, errors="replace", timeout=sure)
    except FileNotFoundError:
        raise Hata("%s komutu yok. Bu işlem yalnız Proxmox sunucusunda çalışır." % a[0])
    except subprocess.TimeoutExpired:
        raise Hata("%s %d saniyede yanıt vermedi." % (a[0], sure))
    return p.returncode, p.stdout, p.stderr


def sebep(err):
    """Hatanın tek satırlık nedeni. Parametre hatasında son satır nedeni değil komutun kullanımını yazar."""
    _, var, parametre = err.partition("Parameter verification failed.")
    neden = re.findall(r"^([a-z][a-z0-9-]*: .+)$", parametre, re.M) if var else []
    if neden:
        return "; ".join(neden)[:300]
    return (err.strip().splitlines() or ["neden bildirilmedi"])[-1][:300]


def api(yol, *a):
    rc, out, err = kos("pvesh", "get", yol, *a, "--output-format", "json")
    if rc:
        raise Hata("Proxmox yanıtı alınamadı (%s): %s" % (yol, sebep(err)))
    try:
        return json.loads(out)
    except ValueError:
        raise Hata("Proxmox yanıtı anlaşılamadı (%s)." % yol)


def dugum():
    return os.environ.get("MOTOR_DUGUM") or os.uname().nodename.split(".")[0]


def oku_dosya(yol):
    try:
        with open(KOK + yol, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def anahtar_izi(satir):
    """"tür gövde …" → SHA256 parmak izi; okunamazsa boş."""
    f = str(satir).split()
    try:
        return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(f[1], validate=True)).digest()).decode().rstrip("=")
    except (IndexError, ValueError):
        return ""


GENEL = {"vm-vol": "images", "ct-vol": "rootdir"}                                    # yeni Proxmox'un içerik adları → genel adları


def depo_ayarlari():
    """{ad: ayar}; parola burada yoktur."""
    return {str(c.get("storage")): c for c in api("/storage")}


def depo_turleri(c):
    return [t for t in str(c.get("content") or "").split(",") if t and t != "none"]


def depo_yeri(c):
    tur = c.get("type")
    if tur in ("nfs", "pbs"):
        return "%s:%s" % (c.get("server", ""), c.get("export" if tur == "nfs" else "datastore", ""))
    if tur == "cifs":
        return "//%s/%s" % (c.get("server", ""), c.get("share", ""))
    if tur == "lvmthin":
        return "%s/%s" % (c.get("vgname", ""), c.get("thinpool", ""))
    return str(c.get("path") or c.get("vgname") or c.get("pool") or "")


def depo_kullananlar():
    """{depo: {konuk no}}: diskler, takılı ISO'lar ve snapshot'lar; kümenin öbür sunucuları dahil."""
    r = {}
    for klasor in ("qemu-server", "lxc"):
        for yol in glob.glob(KOK + "/etc/pve/nodes/*/%s/*.conf" % klasor) + glob.glob(KOK + "/etc/pve/%s/*.conf" % klasor):
            for satir in oku_dosya(yol[len(KOK):]).splitlines():
                m = re.match(r"(?:(?:ide|sata|scsi|virtio|efidisk|tpmstate|unused|mp)[0-9]+|rootfs|vmstate): (?:[a-z]+=)?([A-Za-z][A-Za-z0-9_.-]*):", satir)
                if m:
                    r.setdefault(m.group(1), set()).add(os.path.basename(yol)[:-5])
    return r


def depo_listesi():
    """Genel bakış için bütün depolar; etkin olmayanlar dahil."""
    kullanan = depo_kullananlar()
    try:
        ayarlar = depo_ayarlari()
    except Hata:                                                                    # ayrıntı okunamadı; liste yine gösterilir
        ayarlar = {}
    return [{"name": str(s["storage"]), "type": temiz(s.get("type", "")), "active": bool(s.get("active")), "free": int(s.get("avail") or 0) // GB, "total": int(s.get("total") or 0) // GB,
             "iso": bool(s.get("active")) and "iso" in str(s.get("content", "")).split(","), "off": bool(tam(ayarlar.get(str(s["storage"]), {}).get("disable"))), "where": temiz(depo_yeri(ayarlar.get(str(s["storage"]), {}))),
             "content": [temiz(GENEL.get(t, t)) for t in depo_turleri(s)], "used": sorted(kullanan.get(str(s["storage"]), ()), key=int)}
            for s in api("/nodes/%s/storage" % dugum()) if DEPO.fullmatch(str(s.get("storage", "")))]


def sunucu_durumu():
    """Son ölçüm (Proxmox kendisi birkaç saniyede bir ölçer); alınamazsa None, okumanın gerisi sürer."""
    try:
        n = next(n for n in api("/nodes") if n.get("node") == dugum())
        surum = api("/nodes/%s/version" % dugum()).get("version", "")
        yuzde = round(min(1.0, max(0.0, float(n.get("cpu") or 0))) * 100)
    except (Hata, StopIteration, TypeError, ValueError, AttributeError):
        return None
    return {"cpu": yuzde, "memory": tam(n.get("maxmem")) // 1024 ** 2, "memoryUsed": tam(n.get("mem")) // 1024 ** 2, "disk": tam(n.get("maxdisk")) // GB, "diskUsed": tam(n.get("disk")) // GB, "uptime": tam(n.get("uptime")), "version": temiz(surum)}


def gorev_durumu(g):
    """Süren görevde boş; Proxmox onu "RUNNING" diye yazar."""
    d = temiz(g.get("status") or "")
    return "" if d == "RUNNING" else d


def gorevler():
    """Proxmox'un son görevleri, yeniden eskiye; durumu boş olan sürüyordur."""
    try:
        hepsi = api("/nodes/%s/tasks" % dugum(), "--source", "all", "--limit", "30")
    except Hata:
        return []
    r = [{"type": temiz(g.get("type", "")), "id": temiz(g.get("id", "")), "user": temiz(g.get("user", "")), "start": tam(g.get("starttime")), "end": tam(g.get("endtime")), "status": gorev_durumu(g), "upid": str(g.get("upid", ""))} for g in hepsi]
    r, n = sorted(r, key=lambda g: -g["start"]), 0
    for g in r:
        upid, g["log"] = g.pop("upid"), []
        if g["status"] in ("", "OK") or n == 5 or not re.fullmatch(r"UPID:[A-Za-z0-9:._@!-]{1,250}", upid):
            continue
        n += 1                                                                      # en yeni beş sorunlu görevin son satırları
        try:
            g["log"] = [temiz(s.get("t", "")) for s in api("/nodes/%s/tasks/%s/log" % (dugum(), upid), "--limit", "5000")][-15:]
        except (Hata, AttributeError, TypeError):
            pass
    return r


def grafik(yol):
    """Son 24 saat → {cpu: [%], memory: [%]}, 30 dakikalık 48 ortalama; ölçüm olmayan dilim -1. Alınamazsa boş."""
    try:
        r = [x for x in api(yol + "/rrddata", "--timeframe", "day", "--cf", "AVERAGE") if x.get("time")]
        son = max(tam(x["time"]) for x in r)
    except (Hata, ValueError, AttributeError, TypeError):
        return {"cpu": [], "memory": []}
    dilim = [([], []) for _ in range(48)]
    for x in r:
        k = 47 - (son - tam(x["time"])) // 1800
        if k < 0:
            continue
        toplam, kullanilan = x.get("memtotal") or x.get("maxmem"), x.get("memused") if x.get("memused") is not None else x.get("mem")
        if x.get("cpu") is not None:
            dilim[k][0].append(float(x["cpu"]) * 100)
        if toplam and kullanilan is not None:
            dilim[k][1].append(float(kullanilan) * 100 / float(toplam))
    cpu, bellek = ([min(100, max(0, round(sum(d[n]) / len(d[n])))) if d[n] else -1 for d in dilim] for n in (0, 1))
    return {"cpu": cpu, "memory": bellek}


def iso_bul(surum):
    """→ (dosya adı, SHA256): sürümün en yeni Ubuntu Server ISO'su, Ubuntu'nun özet listesinden (TLS doğrulanır)"""
    if not re.fullmatch(r"(?:2[4-9]|[3-9][0-9])\.04", surum):
        raise Hata("Ubuntu sürümü anlaşılamadı: %s" % temiz(surum)[:20])
    vekil = re.search(r"^http_proxy:\s*(\S+)", oku_dosya("/etc/pve/datacenter.cfg"), re.M)        # indirmeyi yapan Proxmox da bunu kullanır
    acici = urllib.request.build_opener(*([urllib.request.ProxyHandler({"http": vekil.group(1), "https": vekil.group(1)})] if vekil else []))
    try:
        with acici.open("%s/%s/SHA256SUMS" % (ISO_KAYNAK, surum), timeout=30) as y:
            metin = y.read(65536).decode("ascii", "replace")
    except (OSError, ValueError) as e:
        raise Hata("Ubuntu'nun indirme sayfasına ulaşılamadı: %s. Hiçbir şey indirilmedi." % temiz(getattr(e, "reason", e)))
    adlar = re.findall(r"^([0-9a-f]{64}) [ *](ubuntu-(%s(?:\.[0-9]{1,2}){0,2})-live-server-amd64\.iso)$" % re.escape(surum), metin, re.M)
    if not adlar:
        raise Hata("Ubuntu %s için Server ISO'su bulunamadı. Hiçbir şey indirilmedi." % surum)
    ozet, ad, _ = max(adlar, key=lambda a: [int(x) for x in a[2].split(".")])
    return ad, ozet


def iso_indir(i):
    surum, depo = str(i.get("iso", "")), str(i.get("depo", ""))
    yer = next((d for d in depo_listesi() if d["name"] == depo and d["iso"]), None)
    if not yer:
        raise Hata("Depo etkin değil ya da ISO tutamıyor: %s" % temiz(depo)[:80])
    ad, ozet = iso_bul(surum)
    birim = "%s:iso/%s" % (depo, ad)

    def var():
        return any(str(x.get("volid", "")) == birim for x in api("/nodes/%s/storage/%s/content" % (dugum(), depo), "--content", "iso"))
    if var():
        print("%s zaten var." % birim)
        return
    if yer["free"] < 4:
        raise Hata("%s deposunda %d GB boş; ISO için en az 4 GB gerekir." % (depo, yer["free"]))
    rc, out, err = kos("pvesh", "create", "/nodes/%s/storage/%s/download-url" % (dugum(), depo), "--content", "iso", "--filename", ad, "--url", "%s/%s/%s" % (ISO_KAYNAK, surum, ad),
                       "--checksum", ozet, "--checksum-algorithm", "sha256", sure=4 * 3600)
    if rc or not var():                                                             # özet tutmazsa Proxmox dosyayı yerine koymaz
        raise Hata("%s: %s" % (ad, sebep(err if err.strip() else out)))
    print("%s indirildi, özeti Ubuntu'nunkiyle aynı." % birim)


def iso_kullanan(birim):
    """ISO'yu kullanan ilk VM'i anlatan cümle (yoksa boş). Proxmox silerken buna bakmaz; ISO'su eksik VM açılmaz."""
    desen = re.compile(r"[:=\s,]%s(?:,|\s*$)" % re.escape(birim), re.M)
    for yol in sorted(glob.glob(KOK + "/etc/pve/nodes/*/qemu-server/*.conf") + glob.glob(KOK + "/etc/pve/qemu-server/*.conf")):    # ortak depoyu kümenin öbür sunucuları da kullanır
        no, baslik = os.path.basename(yol)[:-5], ""
        for satir in oku_dosya(yol[len(KOK):]).splitlines():
            m = re.match(r"\[([^\]]+)\]", satir)
            baslik = m.group(1) if m else baslik
            if not m and not satir.startswith("#") and desen.search(satir):
                if baslik and baslik != "PENDING":
                    return "%s numaralı VM'in %s snapshot'ı bu ISO'yu kullanıyor; önce o snapshot'ı silin." % (no, temiz(baslik)[:40])
                return "%s numaralı VM'e takılı. Kurulumu sürüyorsa tamamlayın; değilse Proxmox'ta VM'in CD sürücüsünden çıkarın." % no
    return ""


def iso_sil(i):
    birim = str(i.get("iso", ""))
    if not ISO.fullmatch(birim) or not UBUNTU.fullmatch(birim.split("/", 1)[1]):
        raise Hata("Yalnız listedeki Ubuntu Server ISO'ları silinir.")
    depo = birim.split(":", 1)[0]
    if not any(d["name"] == depo and d["iso"] for d in depo_listesi()):
        raise Hata("Depo etkin değil ya da ISO tutamıyor: %s" % depo)

    def var():
        return any(str(x.get("volid", "")) == birim for x in api("/nodes/%s/storage/%s/content" % (dugum(), depo), "--content", "iso"))
    if not var():
        raise Hata("ISO bulunamadı: %s. Yeniden okuyun." % birim)
    neden = iso_kullanan(birim)
    if neden:
        raise Hata(neden)
    rc, out, err = kos("pvesm", "free", birim, sure=UZUN)
    if rc or var():
        raise Hata(sebep(err if err.strip() else out))
    print("ISO silindi: %s" % birim)


def depolar():
    """Etkin depolar: {ad: (içerik türleri, boş GB, toplam GB)}. Yeni Proxmox depoyu yalnız VM ya da yalnız container diskine ayırabilir; genel adına çevrilir."""
    return {str(s["storage"]): ([GENEL.get(t, t) for t in str(s.get("content", "")).split(",")], int(s.get("avail") or 0) // GB, int(s.get("total") or 0) // GB)
            for s in api("/nodes/%s/storage" % dugum()) if s.get("active") and DEPO.fullmatch(str(s.get("storage", "")))}


def donanim():
    """→ (bellek GB, çekirdek); okunamayan 0"""
    m = re.search(r"^MemTotal:\s+(\d+) kB", oku_dosya("/proc/meminfo"), re.M)
    return int(m.group(1)) // 1024 ** 2 if m else 0, len(re.findall(r"^processor\s*:", oku_dosya("/proc/cpuinfo"), re.M))


def kopruler():
    k = {str(n.get("iface", "")): {"cidr": temiz(n.get("cidr") or ""), "gateway": temiz(n.get("gateway") or "")} for n in api("/nodes/%s/network" % dugum(), "--type", "any_bridge")}
    return {ad: k[ad] for ad in sorted(k) if KOPRU.fullmatch(ad)}


def ortam():
    """Yeni VM için gereken her şey: depolar, ISO'lar, köprüler, sınırlar."""
    d, o = dugum(), {"depo": {}, "ct": {}, "yedek": {}, "sablon": {}, "iso": [], "cd": [], "ag": []}
    for ad, (tur, bos, toplam) in depolar().items():
        for icerik, yer in (("images", "depo"), ("rootdir", "ct"), ("backup", "yedek"), ("vztmpl", "sablon")):
            if icerik in tur:
                o[yer][ad] = (bos, toplam)
        if "iso" in tur:
            for i in api("/nodes/%s/storage/%s/content" % (d, ad), "--content", "iso"):
                v = str(i.get("volid", ""))
                if ISO.fullmatch(v) and not AYAR_ISO.search(v):
                    o["cd"].append(v)
                if ISO.fullmatch(v) and UBUNTU.fullmatch(v.split("/", 1)[1]):
                    o["iso"].append(v)
    o["kopru"] = kopruler()
    o["ag"] = list(o["kopru"])
    o["bellek"], o["cekirdek"] = donanim()
    o["kvm"] = os.path.exists(KOK + "/dev/kvm")
    o["kume"] = os.path.exists(KOK + "/etc/pve/corosync.conf")
    return o


def istek_ayir(metin, alanlar, sayilar):
    """`ad=web1 cekirdek=2 …` → sözlük; bilinmeyen, eksik ya da yinelenen alan reddedilir. Ortak alanlar da burada denetlenir."""
    v = {}
    for parca in metin.split():
        k, esit, deger = parca.partition("=")
        if not esit or k not in alanlar or k in v or not deger:
            raise Hata("İstek anlaşılamadı: %s" % parca[:60])
        v[k] = deger
    eksik = [a for a in alanlar if a not in v]
    if eksik:
        raise Hata("İstekte eksik alan var: %s" % ", ".join(eksik))
    for k in sayilar:
        if not re.fullmatch(r"[1-9][0-9]{0,8}", v[k]):
            raise Hata("%s pozitif bir tam sayı olmalı." % k)
        v[k] = int(v[k])
    if not AD.fullmatch(v["ad"]):
        raise Hata("Ad küçük harf, rakam ve tireden oluşmalı.")
    if not KULLANICI.fullmatch(v["kullanici"]) or v["kullanici"] in RESERVED:
        raise Hata("Bu kullanıcı adı kullanılamaz: %s" % v["kullanici"][:40])
    if not DEPO.fullmatch(v["depo"]) or not KOPRU.fullmatch(v["ag"]):
        raise Hata("Depo ya da ağ adı geçersiz.")
    if not 100 <= v["no"] <= 999999999:
        raise Hata("Numara 100 ya da daha büyük olmalı.")
    return v


def istek_coz(metin):
    lvm = "duzen=lvm" in metin.split()
    boyutlar = [b[0] for b in BOLUM] if lvm else []
    v = istek_ayir(metin, ["no", "ad", "kullanici", "tur", "cekirdek", "bellek", "disk", "depo", "iso", "ag", "duzen"] + boyutlar, ["no", "cekirdek", "bellek", "disk"] + boyutlar)
    if v["tur"] not in ("docker", "sunucu"):
        raise Hata("Tür docker ya da sunucu olmalı.")
    if v["duzen"] not in ("lvm", "tek"):
        raise Hata("Düzen lvm ya da tek olmalı.")
    if not ISO.fullmatch(v["iso"]):
        raise Hata("ISO adı geçersiz.")
    if lvm:                                                                        # başka alt sınır yok: küçük disk uyarısı KeyLab'dadır
        v["bos"] = v["disk"] - SABIT - sum(v[b] for b in boyutlar)
        if v["bos"] < 1:
            raise Hata("Bölümler diske sığmıyor: en az 1 GB boş kalmalı. Küçük diskte tek bölüm kullanın.")
    return v


def kapasite(cekirdek, mb):
    bellek, var = donanim()
    if var and cekirdek > var:
        raise Hata("Bu sunucuda %d işlemci çekirdeği var." % var)
    if bellek and mb >= (bellek + 1) * 1024:                                        # MemTotal'ın küsuru atılmıştır
        raise Hata("Bu sunucuda %d GB bellek var." % bellek)


def yer_denetle(v, o, yer, mb):
    """VM ve container açmanın ortak denetimi."""
    if o["kume"]:
        raise Hata("Bu Proxmox bir kümenin parçası; yalnız tek sunucu destekleniyor.")
    if v["ag"] not in o["ag"]:
        raise Hata("Ağ köprüsü yok: %s" % v["ag"])
    if v["depo"] not in o[yer]:
        raise Hata("Depo etkin değil ya da %s diski tutamıyor: %s" % ("VM" if yer == "depo" else "container", v["depo"]))
    kapasite(v["cekirdek"], mb)
    if any(m.get("name") == v["ad"] for yol, _ in KOMUT.values() for m in api("/nodes/%s/%s" % (dugum(), yol))):
        raise Hata("%s adında bir VM ya da container zaten var." % v["ad"])
    if kos("pvesh", "get", "/cluster/nextid", "--vmid", str(v["no"]))[0]:
        raise Hata("%d numarası dolu. Var olana dokunulmadı; yeniden okuyup deneyin." % v["no"])


def anahtar_denetle(i):
    if not ANAHTAR.fullmatch(str(i.get("anahtar", ""))):
        raise Hata("SSH açık anahtarı geçersiz (tür ve gövde, açıklamasız tek satır).")


def denetle(i):
    v = istek_coz(str(i.get("istek", "")))
    anahtar_denetle(i)
    o = ortam()
    if not o["kvm"]:
        raise Hata("Bu sunucuda donanım sanallaştırması (KVM) kapalı, VM çalışmaz. Proxmox'un kendisi bir VM ise dış tarafta iç içe sanallaştırmayı açın.")
    if v["iso"] not in o["iso"]:
        raise Hata("Ubuntu Server ISO'su bulunamadı: %s" % v["iso"])
    yer_denetle(v, o, "depo", v["bellek"] * 1024)
    v["ayar"] = "%s:iso/keylab-ayar-%d.iso" % (v["iso"].split(":")[0], v["no"])
    v["ayar_yolu"] = ayar_yolu(v["ayar"])
    if os.path.lexists(v["ayar_yolu"]):
        raise Hata("Ayar ISO'su zaten var, üstüne yazılmadı: %s" % v["ayar"])
    return v


def sablonlar(depo):
    """→ {şablon adı: birim, indirilmemişse boş}: depolardakiler ve Proxmox'un kendi listesindekiler (yalnız Debian ve Ubuntu)"""
    r = {}
    try:
        for s in api("/nodes/%s/aplinfo" % dugum()):
            if SABLON.fullmatch(str(s.get("template", ""))):
                r[s["template"]] = ""
    except Hata:                                                                    # liste hiç indirilmemiş olabilir; depodakiler yeter
        pass
    for ad in depo:
        for s in api("/nodes/%s/storage/%s/content" % (dugum(), ad), "--content", "vztmpl"):
            birim = str(s.get("volid", ""))
            if SABLON.fullmatch(birim.partition(":vztmpl/")[2]):
                r[birim.partition(":vztmpl/")[2]] = birim
    return r


def adres_denetle(ip, gw, no="", kendi=()):
    """Sabit IPv4 (önekli) ve ağ geçidi (ek kartta boş): aynı ağda, kullanılabilir ve boşta olmalı. `no` konuğunun `kendi` adresleri dolu sayılmaz."""
    try:
        if not re.fullmatch(r"[0-9.]{7,15}/[0-9]{1,2}", ip):
            raise ValueError
        a, g = ipaddress.IPv4Interface(ip), ipaddress.IPv4Address(gw) if gw else None
    except ValueError:
        raise Hata("Sabit IP 192.168.1.50/24, ağ geçidi 192.168.1.1 biçiminde olmalı.")
    ag = a.network
    if not 8 <= ag.prefixlen <= 30 or a.ip in (ag.network_address, ag.broadcast_address) or a.ip.is_loopback or a.ip.is_multicast or a.ip.is_link_local:
        raise Hata("%s bir cihaza verilebilecek bir adres değil." % ip)
    if g and (g not in ag or g in (a.ip, ag.network_address, ag.broadcast_address)):
        raise Hata("Ağ geçidi %s, %s ağında kullanılabilir başka bir adres olmalı." % (gw, ag))
    desen = re.compile(r"\bip=%s(?:/|,|$)" % re.escape(str(a.ip)), re.M)               # kapalı konuklar ping'e yanıt vermez
    for yol in sorted(glob.glob(KOK + "/etc/pve/lxc/*.conf") + glob.glob(KOK + "/etc/pve/qemu-server/*.conf")):
        if os.path.basename(yol) != no + ".conf" and desen.search(re.split(r"^\[", oku_dosya(yol[len(KOK):]), maxsplit=1, flags=re.M)[0]):
            raise Hata("%s adresi %s numaralı konuğa verilmiş." % (a.ip, os.path.basename(yol)[:-5]))
    if str(a.ip) in kendi:
        return
    try:
        dolu = kos("ping", "-n", "-c", "2", "-W", "1", str(a.ip), sure=15)[0] == 0
    except Hata:
        dolu = print("UYARI: ping çalışmadı; adresin boş olduğu denetlenemedi.")
    if dolu:
        raise Hata("%s adresini ağda başka bir cihaz kullanıyor." % a.ip)


def ct_denetle(i):
    metin = str(i.get("istek", ""))
    sabit = ["ip", "gw"] if re.search(r"(?:^|\s)(?:ip|gw)=", metin) else []
    v = istek_ayir(metin, ["no", "ad", "kullanici", "cekirdek", "bellek", "disk", "depo", "sablon", "ag"] + sabit, ["no", "cekirdek", "bellek", "disk"])
    anahtar_denetle(i)
    if v["bellek"] < 64:
        raise Hata("Bellek en az 64 MB olmalı.")
    o = ortam()
    yer_denetle(v, o, "ct", v["bellek"])
    if sabit:
        adres_denetle(v["ip"], v["gw"])
    hepsi = sablonlar(o["sablon"])
    if v["sablon"] not in hepsi:
        raise Hata("Container şablonu bulunamadı: %s" % temiz(v["sablon"])[:80])
    v["birim"] = hepsi[v["sablon"]]
    if not v["birim"]:
        if not o["sablon"]:
            raise Hata("Şablon indirilecek depo yok: Proxmox'ta bir deponun içeriğine Container template ekleyin.")
        v["inecek"] = "local" if "local" in o["sablon"] else sorted(o["sablon"])[0]
    return v


def ct_ozet(v):
    print("Container %d (%s): %d çekirdek, %d MB bellek, %d GB disk (%s), ağ %s, adres %s" % (v["no"], v["ad"], v["cekirdek"], v["bellek"], v["disk"], v["depo"], v["ag"], v.get("ip", "DHCP")))
    print("Şablon: %s%s, kullanıcı %s, SSH yalnız anahtarla" % (v["sablon"], "" if v["birim"] else " (önce indirilecek)", v["kullanici"]))


# container'ın içinde bash'in stdin'inden koşar: parola özeti komut satırında görünmez. Değerler denetlenmiştir, tırnak taşıyamaz.
CT_KUR = r"""set -eu
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C
timeout 60 systemctl is-system-running --wait >/dev/null 2>&1 </dev/null || true
if ! command -v sudo >/dev/null || ! command -v sshd >/dev/null; then
    for n in 1 2 3 4 5 6; do
        apt-get update -qq >/dev/null 2>&1 </dev/null && apt-get install -y -qq sudo openssh-server >/dev/null 2>&1 </dev/null && break
        sleep 5
    done
    command -v sudo >/dev/null && command -v sshd >/dev/null || { echo "sudo kurulamadı; container internete çıkamıyor olabilir" >&2; exit 1; }
fi
id -u "@K@" >/dev/null 2>&1 || useradd -m -s /bin/bash "@K@"
usermod -aG sudo "@K@"
printf '%s
' '@K@:@O@' | chpasswd -e
ev=$(getent passwd "@K@" | cut -d: -f6)
install -d -m 700 -o "@K@" -g "@K@" "$ev/.ssh"
printf '%s
' '@A@' > "$ev/.ssh/authorized_keys"
chown "@K@:@K@" "$ev/.ssh/authorized_keys"; chmod 600 "$ev/.ssh/authorized_keys"
mkdir -p /etc/ssh/sshd_config.d
printf 'PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
' > /etc/ssh/sshd_config.d/10-keylab.conf
mkdir -p /run/sshd; sshd -t
systemctl try-reload-or-restart ssh </dev/null
"""


def ct_kur(i):
    v = ct_denetle(i)
    ozet, no = parola_ozeti(i), str(v["no"])
    if not v["birim"]:
        print("Şablon indiriliyor: %s" % v["sablon"])
        rc, _, err = kos("pveam", "download", v["inecek"], v["sablon"], sure=3600)
        if rc:
            raise Hata("Şablon indirilemedi: %s" % sebep(err))
        v["birim"] = "%s:vztmpl/%s" % (v["inecek"], v["sablon"])
    aciklama = "keylab kullanici=%s anahtar=%s" % (v["kullanici"], anahtar_izi(i["anahtar"]))
    rc, _, err = kos("pct", "create", no, v["birim"], "--hostname", v["ad"], "--tags", ETIKET["ct"], "--description", aciklama, "--unprivileged", "1", "--features", "nesting=1",
                     "--cores", str(v["cekirdek"]), "--memory", str(v["bellek"]), "--swap", "512", "--rootfs", "%s:%d" % (v["depo"], v["disk"]),
                     "--net0", "name=eth0,bridge=%s,ip=%s" % (v["ag"], "%s,gw=%s" % (v["ip"], v["gw"]) if "ip" in v else "dhcp"), sure=1800)
    if rc:
        raise Hata("Container açılamadı: %s" % sebep(err))
    yarim = " Container %s yarım kaldı; kartından silip yeniden deneyin." % no
    rc, _, err = kos("pct", "start", no, sure=300)
    if rc:
        raise Hata("Container başlatılamadı: %s.%s" % (sebep(err), yarim))
    betik = CT_KUR.replace("@K@", v["kullanici"]).replace("@O@", ozet).replace("@A@", i["anahtar"])
    rc, _, err = kos("pct", "exec", no, "--", "/bin/bash", "-s", stdin=betik, sure=900)
    if rc:
        raise Hata("Kullanıcı ve SSH kurulamadı: %s.%s" % (sebep(err), yarim))
    rc, _, err = kos("pct", "set", no, "--description", aciklama + " hazir=1")       # kart ancak bundan sonra "hazır" sayar
    if rc:
        raise Hata("Container kuruldu ama işaretlenemedi: %s.%s" % (sebep(err), yarim))
    print("Container %s (%s) kuruldu ve açık." % (no, v["ad"]))


def parola_ozeti(i):
    parola = str(i.get("parola") or "")
    if not 12 <= len(parola) <= 200 or not parola.isprintable():
        raise Hata("Parola en az 12 karakter olmalı. Hiçbir şey yapılmadı.")
    rc, ozet, err = kos("openssl", "passwd", "-6", "-stdin", stdin=parola + "\n")
    if rc or not re.fullmatch(r"\$6\$[./A-Za-z0-9]+\$[./A-Za-z0-9]+", ozet.strip()):
        raise Hata("Parola özeti üretilemedi: %s" % sebep(err))
    return ozet.strip()


def ayar_yolu(birim):
    rc, out, err = kos("pvesm", "path", birim)
    yol = out.strip()
    if rc or not yol.startswith("/") or os.path.basename(yol) != birim.split("/", 1)[1]:
        raise Hata("Ayar ISO'sunun yeri bulunamadı: %s" % sebep(err))
    if not os.path.isdir(os.path.dirname(yol)):
        raise Hata("ISO klasörü yok: %s" % os.path.dirname(yol))
    return yol


def ozet_yaz(v):
    print("VM %d (%s): %d çekirdek, %d GB bellek, %d GB disk (%s), ağ %s" % (v["no"], v["ad"], v["cekirdek"], v["bellek"], v["disk"], v["depo"], v["ag"]))
    print("Kurulum: %s, kullanıcı %s, SSH yalnız anahtarla" % (v["iso"], v["kullanici"]))
    if v["duzen"] == "lvm":
        print("Bölümler (GB): /boot/efi 1, /boot 2, " + ", ".join("%s %d" % (yol or "swap", v[ad]) for ad, yol in BOLUM) + ", boş %d" % v["bos"])
    else:
        print("Bölümler: tek kök bölümü (ayrı /var, /home ve swap yok)")


def autoinstall(v, ozet, anahtar):
    """Subiquity ayarı. Üst dizin alt dizinden önce bağlanır."""
    ortak, lvm = {"wipe": "superblock", "preserve": False}, v["duzen"] == "lvm"
    c = [{"type": "disk", "id": "disk0", "match": {"size": "largest"}, "ptable": "gpt", "wipe": "superblock-recursive", "preserve": False, "grub_device": False},
         {"type": "partition", "id": "p-efi", "device": "disk0", "number": 1, "size": "1G" if lvm else "512M", "flag": "boot", "grub_device": True, **ortak},
         {"type": "format", "id": "f-efi", "volume": "p-efi", "fstype": "fat32", "preserve": False}]
    if lvm:
        c += [{"type": "partition", "id": "p-boot", "device": "disk0", "number": 2, "size": "2G", **ortak},
              {"type": "format", "id": "f-boot", "volume": "p-boot", "fstype": "ext4", "preserve": False},
              {"type": "partition", "id": "p-lvm", "device": "disk0", "number": 3, "size": -1, **ortak},
              {"type": "lvm_volgroup", "id": "vg0", "name": VG, "devices": ["p-lvm"], "preserve": False}]
        for ad, yol in BOLUM:
            c.append({"type": "lvm_partition", "id": "lv-" + ad, "name": ad, "volgroup": "vg0", "size": "%dG" % v[ad], **ortak})
            c.append({"type": "format", "id": "f-" + ad, "volume": "lv-" + ad, "fstype": "ext4" if yol else "swap", "preserve": False})
        sira = [("root", "/"), ("boot", "/boot"), ("efi", "/boot/efi")] + BOLUM[1:]
    else:
        c += [{"type": "partition", "id": "p-root", "device": "disk0", "number": 2, "size": -1, **ortak},
              {"type": "format", "id": "f-root", "volume": "p-root", "fstype": "ext4", "preserve": False}]
        sira = [("root", "/"), ("efi", "/boot/efi")]
    c += [{"type": "mount", "id": "m-" + ad, "device": "f-" + ad, "path": yol} for ad, yol in sira]
    return {"autoinstall": {"version": 1, "locale": "en_US.UTF-8", "keyboard": {"layout": "tr"},
                            "identity": {"hostname": v["ad"], "username": v["kullanici"], "password": ozet},
                            "ssh": {"install-server": True, "allow-pw": False, "authorized-keys": [anahtar]},
                            "packages": ["qemu-guest-agent"], "shutdown": "poweroff",
                            "storage": {"swap": {"size": 0}, "config": c}}}


def kur(i):
    v = denetle(i)
    ozet = parola_ozeti(i)
    gecici = tempfile.mkdtemp(prefix="keylab-vm.")
    try:
        os.mkdir(gecici + "/icerik")
        with open(gecici + "/icerik/user-data", "w", encoding="utf-8") as f:       # JSON, YAML'ın alt kümesidir: kaçış sorunu olmaz
            f.write("#cloud-config\n" + json.dumps(autoinstall(v, ozet, i["anahtar"]), indent=1) + "\n")
        with open(gecici + "/icerik/meta-data", "w", encoding="utf-8") as f:
            f.write("instance-id: keylab-%d-%d\n" % (v["no"], time.time()))
        rc, _, err = kos("genisoimage", "-quiet", "-iso-level", "3", "-J", "-R", "-V", "cidata", "-o", gecici + "/ayar.iso", gecici + "/icerik")
        if rc:
            raise Hata("Ayar ISO'su üretilemedi: %s" % sebep(err))
        with open(gecici + "/ayar.iso", "rb") as kaynak:
            fd = os.open(v["ayar_yolu"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)   # bu arada oluştuysa üstüne yazılmaz
            with os.fdopen(fd, "wb") as hedef:
                shutil.copyfileobj(kaynak, hedef)
    except OSError as e:
        raise Hata("Ayar ISO'su yazılamadı: %s" % e.strerror)
    finally:
        shutil.rmtree(gecici, ignore_errors=True)
    aciklama = " ".join(["keylab kullanici=%s tur=%s duzen=%s" % (v["kullanici"], v["tur"], v["duzen"])] + ["%s=%d" % (b[0], v[b[0]]) for b in BOLUM if b[0] in v])
    aciklama += " anahtar=" + anahtar_izi(i["anahtar"])                              # KeyLab VM'i eklerken hangi anahtarı kullanacağını bundan bulur
    no = str(v["no"])
    rc, _, err = kos("qm", "create", no, "--name", v["ad"], "--tags", ETIKET["vm"], "--description", aciklama, "--ostype", "l26", "--machine", "q35", "--bios", "ovmf",
                     "--efidisk0", v["depo"] + ":1,efitype=4m,pre-enrolled-keys=1", "--cores", str(v["cekirdek"]), "--cpu", "host", "--memory", str(v["bellek"] * 1024),
                     "--agent", "enabled=1", "--scsihw", "virtio-scsi-single", "--scsi0", "%s:%d,discard=on,iothread=1" % (v["depo"], v["disk"]),
                     "--net0", "virtio,bridge=" + v["ag"], "--ide2", v["iso"] + ",media=cdrom", "--ide3", v["ayar"] + ",media=cdrom",
                     "--boot", "order=scsi0;ide2", sure=600)
    if rc:
        os.unlink(v["ayar_yolu"])                                                  # bu koşuda biz yazdık; içinde parola özeti var
        raise Hata("VM açılamadı: %s" % sebep(err))
    rc, _, err = kos("qm", "start", no, sure=300)
    if rc:
        raise Hata("VM %s açıldı ama başlatılamadı: %s. Proxmox ekranından başlatabilirsiniz." % (no, sebep(err)))
    print("VM %s başladı. Proxmox'ta VM %s > Console'u açın ve \"Continue with autoinstall? (yes|no)\" sorusuna yes yazın." % (no, no))
    print("Kurulum bitince VM kendini kapatır. Sonra KeyLab'da \"Kurulumu tamamla\" düğmesine basın.")


def tam(x):
    try:
        return max(0, int(float(x or 0)))
    except (TypeError, ValueError):
        return 0


def bizim(tur, m):
    return ETIKET[tur] in re.split(r"[;, ]", str(m.get("tags") or ""))


def konuklar():
    """→ [(tür, numara, API kaydı)], numara sırasıyla; kalıplar yok."""
    r = []
    for tur, (yol, _) in KOMUT.items():
        for m in api("/nodes/%s/%s" % (dugum(), yol)):
            if not m.get("template") and re.fullmatch(r"[1-9][0-9]{2,8}", str(m.get("vmid", ""))):
                r.append((tur, str(m["vmid"]), m))
    return sorted(r, key=lambda k: int(k[1]))


def konuk(i):
    """İstekteki "tür numara ad" → (tür, numara, kayıt). Ad tutmazsa durur: liste okunduktan sonra numara başka konuğa geçmiş olabilir."""
    tur, no, ad = (str(i.get("konuk", "")).split(" ", 2) + ["", "", ""])[:3]
    if tur not in KOMUT or not re.fullmatch(r"[1-9][0-9]{2,8}", no):
        raise Hata("Hedef anlaşılamadı.")
    m = next((m for t, n, m in konuklar() if (t, n) == (tur, no)), None)
    if m is None:
        raise Hata("%s numaralı konuk yok. Listeyi yeniden okuyun." % no)
    if str(m.get("name") or "") != ad:
        raise Hata("%s numaranın adı artık %s. Listeyi yeniden okuyun; hiçbir şey yapılmadı." % (no, temiz(m.get("name") or "")))
    return tur, no, m


def guc(i):
    tur, no, m = konuk(i)
    is_, komut, acik = str(i.get("guc", "")), KOMUT[tur][1], m.get("status") == "running"
    metin = {"start": "başlatıldı", "shutdown": "kapatıldı", "reboot": "yeniden başlatıldı", "stop": "zorla durduruldu"}
    if is_ not in metin:
        raise Hata("Güç işlemi anlaşılamadı.")
    if acik == (is_ == "start"):
        print("%s (%s) zaten %s." % (m.get("name"), no, "çalışıyor" if acik else "kapalı"))
        return
    bekle = ["--timeout", "120"] if is_ in ("shutdown", "reboot") else []
    rc, _, err = kos(komut, is_, no, *bekle, sure=300)
    if rc:
        raise Hata("%s (%s): %s%s" % (m.get("name"), no, sebep(err), " Kapanmıyorsa \"Zorla durdur\" kullanılabilir; kaydedilmemiş veri kaybolabilir." if bekle else ""))
    print("%s (%s) %s." % (m.get("name"), no, metin[is_]))


def guc_toplu(i):
    """`konuk=101:web1,102:dns` + start|shutdown: Proxmox'un açılış sırasıyla başlatır ya da ters sırayla kapatır. Önce hepsi denetlenir; zorlamaz."""
    is_, secim = str(i.get("guc", "")), {}
    if is_ not in ("start", "shutdown"):
        raise Hata("Güç işlemi anlaşılamadı.")
    for parca in secenek(i, "konuk").get("konuk", "").split(","):
        x = re.fullmatch(r"([1-9][0-9]{2,8}):([A-Za-z0-9][A-Za-z0-9.-]{0,252})", parca)
        if not x or x.group(1) in secim:
            raise Hata("İstek anlaşılamadı: %s" % temiz(parca)[:60])
        secim[x.group(1)] = x.group(2)
    hepsi, l = {no: (tur, m) for tur, no, m in konuklar()}, []
    for no, ad in secim.items():
        tur, m = hepsi.get(no, ("", {}))
        if not tur or str(m.get("name") or "") != ad:
            raise Hata("%s numaralı konuk yok ya da adı değişmiş. Listeyi yeniden okuyun; hiçbir şey yapılmadı." % no)
        hazir_mi(tur, no, m, api_ayar(tur, no))
        if (m.get("status") == "running") == (is_ == "shutdown"):
            l.append((tur, no, ad))
    if not l:
        print("Seçilenlerin hepsi zaten %s." % ("açık" if is_ == "start" else "kapalı"))
        return
    if is_ == "start":
        kalan = konuklari_ac(l)
    else:
        kos("pvesh", "create", "/nodes/%s/stopall" % dugum(), "--force-stop", "0", "--timeout", "180", "--vms", ",".join(no for _, no, _ in l), sure=3600)
        acik = {(t, n) for t, n, m in konuklar() if m.get("status") == "running"}
        kalan = [k for k in l if k[:2] in acik]
    biten = [k for k in l if k not in kalan]
    if biten:
        print("%s: %s." % ("Başlatıldı" if is_ == "start" else "Kapatıldı", liste_yaz(biten)))
    if kalan:
        raise Yarim("%s: %s.%s" % ("açılmayan" if is_ == "start" else "kapanmayan", liste_yaz(kalan), " %s: %s." % ("Başlatıldı" if is_ == "start" else "Kapatıldı", liste_yaz(biten)) if biten else ""))


def sil(i):
    tur, no, m = konuk(i)
    if not bizim(tur, m):
        raise Hata("%s KeyLab'dan açılmadı; buradan silinmez." % no)
    if m.get("status") != "stopped":
        raise Hata("%s açık. Önce kapatın." % m.get("name"))
    iso = ayar_isosu(ayar(tur, no), no)
    rc, _, err = kos(KOMUT[tur][1], "destroy", no, "--purge", "1", sure=600)
    if rc:
        raise Hata("%s (%s): %s" % (m.get("name"), no, sebep(err)))
    if iso:
        ayar_sil(iso)
    print("%s (%s) diskleriyle birlikte silindi. Alınmış yedeklere dokunulmadı." % (m.get("name"), no))


def ayar_dosyasi(tur, no):
    return oku_dosya("/etc/pve/%s/%s.conf" % ({"vm": "qemu-server", "ct": "lxc"}[tur], no))


def bekleyen(tur, no):
    """Yeniden başlatınca geçerli olacak ayar var mı"""
    m = re.search(r"^\[(?:PENDING|pve:pending)\]\n([^\[]*)", ayar_dosyasi(tur, no), re.M)
    return bool(m and [x for x in m.group(1).splitlines() if x.strip() and not x.startswith("meta:")])    # meta: yarım kalan geri yüklemenin kaydı, ayar değil


def ana_disk(tur, c):
    """→ (ad, MB) büyütülecek disk: CT'de rootfs, VM'de açılış diski"""
    ad = "rootfs"
    if tur == "vm":
        diskler = [k for k, v in c.items() if re.fullmatch(r"(?:scsi|virtio|sata|ide)[0-9]+", k) and "media=cdrom" not in str(v) and str(v).split(",")[0] != "none"]
        sira = re.sub(r"^.*?order=", "", str(c.get("boot", ""))).split(",")[0].split(";") + [str(c.get("bootdisk", ""))]
        ad = next((d for d in sira if d in diskler), diskler[0] if len(diskler) == 1 else "")
    m = re.search(r",size=([0-9]+)([MGT])", str(c.get(ad, "")))
    if not m:
        raise Hata("Büyütülecek disk bulunamadı; hiçbir şey yapılmadı.")
    return ad, int(m.group(1)) * {"M": 1, "G": 1024, "T": 1024 ** 2}[m.group(2)]


# VM'in içinde koşan betik ve argümanları yalnız ASCII olmalı: qm, mesajı harf sayısı kadar bayt yazıp keser; VM devamını bekler, istek zaman aşımına düşer.
VM_NEDEN = {"disk-yok": "disk bulunamadı", "fs-buyumedi": "dosya sistemi büyütülemedi", "boyut-gorunmedi": "VM yeni boyutu görmedi", "disk-gorunmedi": "yeni disk VM'de görünmedi", "disk-dolu": "yeni disk boş değil, biçimlendirilmedi", "fstab-dolu": "bu klasöre zaten bir disk bağlı"}


def vm_betik(no, sure, betik, *a):
    """Betiği VM'in içinde koşar. → hata nedeni; başarılıysa boş"""
    rc, out, err = kos("qm", "guest", "exec", no, "--timeout", str(sure), "--", "/bin/sh", "-c", betik, "sh", *a, sure=sure + 30)
    try:
        j = json.loads(out) if not rc else {"err-data": err}
    except ValueError:
        j = {"err-data": out}
    if j.get("exitcode") == 0:
        return ""
    neden = temiz(sebep(str(j.get("err-data") or "")))
    kod, _, gorunen = neden.partition(": ")
    if kod.rstrip(":") == "disk-gorunmedi":
        return "%s (görünenler: %s)" % (VM_NEDEN["disk-gorunmedi"], gorunen or "yok")
    return VM_NEDEN.get(neden, neden)


# VM'in içinde koşar: sh -c BUYUT sh lvm <vg> <lv> | tek <bağlama noktası>. Büyüyen bölüm iki düzende de diskin sonuncusudur.
# growpart LVM'de boş alanı kendisi de ekleyebilir: önceki boş alan bu yüzden ondan önce ölçülür. Kurulumda ayrılan boş pay korunur, tam GB eklenir.
BUYUT = r"""set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
say() { vgs --noheadings --nosuffix --units b -o "$1" "$2" | tr -d ' '; }
once=0
if [ "$1" = lvm ]; then parca=$(pvs --noheadings -o pv_name -S "vg_name=$2" | tr -d ' '); once=$(say vg_free_count "$2"); else parca=$(findmnt -no SOURCE "$2"); fi
ad=$(basename "$(readlink -f "$parca")"); disk=$(basename "$(readlink -f "/sys/class/block/$ad/..")"); no=$(cat "/sys/class/block/$ad/partition")
[ -b "/dev/$disk" ] || { echo disk-yok >&2; exit 1; }
[ ! -e "/sys/class/block/$disk/device/rescan" ] || echo 1 > "/sys/class/block/$disk/device/rescan"
rc=0; c=$(growpart "/dev/$disk" "$no" 2>&1) || rc=$?
[ "$rc" -le 1 ] || { echo "$c" >&2; exit 1; }
udevadm settle -t 10 || true
if [ "$1" = tek ]; then resize2fs "$parca" >/dev/null 2>&1 || { echo fs-buyumedi >&2; exit 1; }; exit 0; fi
pvresize -q "$parca" >/dev/null; sonra=$(say vg_free_count "$2")
gb=$((1073741824 / $(say vg_extent_size "$2"))); ek=$(((sonra - once + gb / 2) / gb * gb))
[ "$ek" -le "$sonra" ] || ek=$((ek - gb))
[ "$ek" -le 0 ] || lvextend -q -r -l "+$ek" "/dev/$2/$3" >/dev/null
"""


def bolum_buyut(no):
    """KeyLab'ın kurduğu, açık VM'de disk sonundaki boş alanı bölüme katar: tek bölümde /, ayrı bölümlerde Docker ise /var, değilse /"""
    c = ayar("vm", no)
    lvm, hedef = c["bilgi"].get("duzen") == "lvm", "var" if c["bilgi"].get("tur") == "docker" else "root"
    neden = vm_betik(no, 300, BUYUT, *(["lvm", VG, hedef] if lvm else ["tek", "/"]))
    if neden:
        raise Hata("VM'in içindeki bölüm büyütülemedi: %s" % neden)
    yol = "/var" if lvm and hedef == "var" else "/"
    gb = (bolumler(lsblk(no)) or {}).get(yol)
    if lvm and gb and gb == int(gb):                                                # kart bölümleri bu kayıtla karşılaştırır
        yeni = re.sub(r"\b%s=\d+" % hedef, "%s=%d" % (hedef, gb), str(c.get("description", "")), count=1)
        rc, _, err = kos("qm", "set", no, "--description", yeni)
        if rc:
            raise Hata("Bölüm büyüdü ama VM'in kaydı güncellenemedi: %s" % sebep(err))
    print("VM'in içinde %s büyüdü%s." % (yol, ", şimdi %g GB" % round(gb, 1) if gb else ""))


def boyut(i):
    """`cekirdek=4 bellek=8192 disk=100`: yalnız yazılanlar değişir. Önce hepsi denetlenir, sonra uygulanır."""
    tur, no, m = konuk(i)
    kim, v, metin = "%s (%s)" % (m.get("name"), no), {}, str(i.get("boyut", ""))
    acik, kendi = m.get("status") == "running", tur == "vm" and bizim(tur, m)
    if metin == "bolum":
        if not kendi or ayar_isosu(ayar(tur, no), no):
            raise Hata("%s: bölüm yalnız KeyLab'ın kurduğu, kurulumu bitmiş VM'de büyütülür." % kim)
        if not acik or not yanit(no):
            raise Hata("%s kapalı ya da yanıt vermiyor. Açıp yeniden deneyin." % kim)
        return bolum_buyut(no)
    for parca in metin.split():
        b = re.fullmatch(r"(cekirdek|bellek|disk)=([1-9][0-9]{0,7})", parca)
        if not b or b.group(1) in v:
            raise Hata("İstek anlaşılamadı: %s" % temiz(parca)[:60])
        v[b.group(1)] = int(b.group(2))
    if not v:
        raise Hata("Değişecek bir şey yazılmadı.")
    c = api("/nodes/%s/%s/%s/config" % (dugum(), KOMUT[tur][0], no))
    if bizim(tur, m) and ayar_isosu(c, no):
        raise Hata("%s: önce kurulumu tamamlayın." % kim)
    ayarlar = []
    kapasite(v.get("cekirdek", 0), v.get("bellek", 0))
    if "cekirdek" in v:
        n, soket = v["cekirdek"], tam(c.get("sockets")) or 1
        if c.get("vcpus") or (tur == "ct" and c.get("cpulimit")):
            raise Hata("%s: Proxmox'ta ayrı bir işlemci sınırı (vcpus ya da cpulimit) ayarlı; çekirdek sayısını Proxmox ekranından değiştirin." % kim)
        if n % soket:
            raise Hata("%s %d işlemci soketli; çekirdek sayısı %d'in katı olmalı." % (kim, soket, soket))
        ayarlar += ["--cores", str(n // soket)]
    if "bellek" in v:
        if v["bellek"] < 64:
            raise Hata("Bellek en az 64 MB olmalı.")
        if tur == "ct" and acik and v["bellek"] <= tam(m.get("mem")) // 1024 ** 2:  # CT'de hemen geçerli olur: kullanılanın altı işlemleri öldürür
            raise Hata("%s şu an %d MB kullanıyor; bundan az verilemez. Önce kapatın." % (kim, tam(m.get("mem")) // 1024 ** 2))
        ayarlar += ["--memory", str(v["bellek"])]
    if "disk" in v:
        disk, simdi = ana_disk(tur, c)
        if v["disk"] * 1024 <= simdi:
            raise Hata("Disk yalnız büyütülebilir; şimdi %g GB." % round(simdi / 1024, 1))
    komut = KOMUT[tur][1]
    if ayarlar:
        rc, _, err = kos(komut, "set", no, *ayarlar, sure=120)
        if rc:
            raise Hata("%s: %s" % (kim, sebep(err)))
        print("%s: %s." % (kim, "yeni değerler, KeyLab'dan ya da Proxmox'tan yeniden başlatınca geçerli olur" if bekleyen(tur, no) else "işlemci ve bellek değişti"))
    if "disk" in v:
        rc, _, err = kos(komut, "resize", no, disk, "%dG" % v["disk"], sure=3600)
        if rc:
            raise Hata("%s: disk büyütülemedi: %s%s" % (kim, sebep(err), " İşlemci ve bellek değişikliği uygulandı." if ayarlar else ""))
        print("%s: disk %d GB oldu.%s" % (kim, v["disk"], "" if tur == "ct" or kendi else " VM'in içindeki bölüm kendiliğinden büyümez."))
        if kendi and not (acik and yanit(no)):
            print("VM kapalı ya da yanıt vermiyor: açıp yeniden okuyun, sonra kartındaki \"Bölümü büyüt\" düğmesine basın.")
        elif kendi:
            try:
                bolum_buyut(no)
            except Hata as e:                                                       # disk büyüdü: okuma sürsün, kart kullanılmayan alanı ve düğmeyi gösterir
                print("UYARI: %s" % e)


def ayar_oku(tur, no):
    """Ayar dosyasının şimdiki bölümü → {anahtar: değer}; API'den hızlıdır, okumada her konuk için kullanılır."""
    ana = re.split(r"^\[", ayar_dosyasi(tur, no), maxsplit=1, flags=re.M)[0]
    return {k: d.strip() for k, _, d in (s.partition(":") for s in ana.splitlines()) if re.fullmatch(r"[a-z]+[0-9]*", k)}


def not_oku(tur, no):
    """Kullanıcının notu. Ayar dosyasında açıklama, başı # olan ve yüzde kodlu satırlardır."""
    ana = re.split(r"^\[", ayar_dosyasi(tur, no), maxsplit=1, flags=re.M)[0]
    metin = aciklama_ayir("\n".join(urllib.parse.unquote(s[1:]) for s in ana.splitlines() if s.startswith("#")))[1]
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", " ", metin)[:2000]


def cd_surucu(c):
    """→ [(ad, takılı birim)]: VM'in CD sürücüleri"""
    return [(k, str(c[k]).split(",")[0]) for k in sorted(c) if re.fullmatch(r"(?:ide|sata|scsi)[0-9]+", k) and "media=cdrom" in str(c[k]) and "cloudinit" not in str(c[k])]


def net_ayir(deger):
    return dict(x.partition("=")[::2] for x in str(deger).split(",") if "=" in x)


def ag_kartlari(c):
    r = []
    for k in sorted((k for k in c if re.fullmatch(r"net[0-9]{1,2}", k)), key=lambda k: int(k[3:])):
        a, mac = net_ayir(c[k]), re.search(r"=((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})(?:,|$)", str(c[k]))
        r.append({"name": k, "mac": mac.group(1).upper() if mac else "", "bridge": temiz(a.get("bridge", "")), "vlan": tam(a.get("tag")), "up": a.get("link_down") != "1", "address": temiz(a.get("ip", ""))})
    return r


def birim_deposu(deger):
    depo, iki, _ = str(deger).split(",")[0].partition(":")
    return depo if iki and DEPO.fullmatch(depo) else ""


def acilis_diski(tur, c):
    """→ [{name, size (GB), path, store}]; anlaşılamazsa boş"""
    try:
        ad, mb = ana_disk(tur, c)
    except Hata:
        return []
    return [{"name": ad, "size": mb // 1024, "path": "", "store": birim_deposu(c[ad])}]


def ek_diskler(tur, c):
    """Açılış diski dışındakiler: [{name, size (GB), path, store}]"""
    r = []
    for k in sorted(c):
        m = re.search(r"(?:^|,)size=([0-9]+)([MGT])", str(c[k]))
        if m and re.fullmatch(r"mp[0-9]+" if tur == "ct" else r"(?:scsi|virtio|sata|ide)[0-9]+", k) and "media=cdrom" not in str(c[k]):
            r.append({"name": k, "size": int(m.group(1)) * {"M": 1, "G": 1024, "T": 1024 ** 2}[m.group(2)] // 1024, "path": temiz(net_ayir(c[k]).get("mp", "")), "store": birim_deposu(c[k])})
    ana = [d["name"] for d in acilis_diski(tur, c)]
    return [d for d in r if d["name"] not in ana]


def hazir_mi(tur, no, m, c):
    """KeyLab'ın açtığı ama kurulumu bitmemiş konuğa dokunulmaz."""
    if bizim(tur, m) and (ayar_isosu(c, no) if tur == "vm" else "hazir=1" not in str(c.get("description", ""))):
        raise Hata("%s (%s): önce kurulumu tamamlayın." % (m.get("name"), no))


def api_ayar(tur, no):
    return api("/nodes/%s/%s/%s/config" % (dugum(), KOMUT[tur][0], no))


def secenek(i, *alanlar):
    v = {}
    for parca in str(i.get("ayar", "")).split():
        k, _, d = parca.partition("=")
        if k not in alanlar or k in v or not d:
            raise Hata("İstek anlaşılamadı: %s" % temiz(parca)[:60])
        v[k] = d
    return v


NOT_SINIR = 600                                                                      # bayt; KeyLab'ın değişken sınırına base64 olarak sığar


def aciklama_ayir(metin):
    """Proxmox açıklaması → (KeyLab'ın kurulum kaydı, kullanıcının notu). Kayıt "keylab " ile başlayan satırdır."""
    satirlar = str(metin or "").split("\n")
    k = next((n for n, s in enumerate(satirlar) if re.match(r"keylab [a-z]+=", s)), -1)
    return (satirlar[k] if k >= 0 else ""), "\n".join(satirlar[:max(k, 0)] + satirlar[k + 1:]).strip()


def not_coz(deger):
    """`not=` değeri: base64url UTF-8, silmek için `-`"""
    if deger == "-":
        return ""
    try:
        metin = base64.b64decode(deger + "=" * (-len(deger) % 4), altchars=b"-_", validate=True).decode("utf-8").replace("\r\n", "\n").strip()
    except ValueError:
        raise Hata("Açıklama anlaşılamadı.")
    if not metin or len(metin.encode()) > NOT_SINIR or re.search(r"[\x00-\x09\x0b-\x1f\x7f]", metin) or re.search(r"^keylab [a-z]+=", metin, re.M):
        raise Hata("Açıklama boş, çok uzun ya da kullanılamayan bir karakter içeriyor.")
    return metin


def sira_oku(c):
    """startup → {order, up, down}; yazılmamış olan -1"""
    d = {"order": -1, "up": -1, "down": -1}
    for p in str(c.get("startup", "")).split(","):
        k, _, x = p.rpartition("=")
        if (k or "order") in d and x.isdigit():
            d[k or "order"] = int(x)
    return d


def ayarla(i):
    """`acilis=1|0 ip=dhcp | ip=…/24 gw=… iso=yok|<birim> sira=2|yok bekle=30|yok kapan=60|yok not=<base64url>|-`: yalnız yazılanlar değişir; önce hepsi denetlenir."""
    tur, no, m = konuk(i)
    v, c, kim, a, metin = secenek(i, "acilis", "ip", "gw", "iso", "sira", "bekle", "kapan", "not"), api_ayar(tur, no), "%s (%s)" % (m.get("name"), no), [], []
    sil_ = []
    if not v:
        raise Hata("Değişecek bir şey yazılmadı.")
    hazir_mi(tur, no, m, c)
    if "acilis" in v:
        if v["acilis"] not in ("0", "1"):
            raise Hata("İstek anlaşılamadı.")
        a += ["--onboot", v["acilis"]]
        metin.append("sunucuyla birlikte %s" % ("başlar" if v["acilis"] == "1" else "başlamaz"))
    if "ip" in v or "gw" in v:
        ag = net_ayir(c.get("net0", ""))
        if tur != "ct" or not ag.get("name"):
            raise Hata("%s: adres yalnız container'ın ilk ağ kartında değişir." % kim)
        if (v.get("ip") == "dhcp") == ("gw" in v):
            raise Hata("Sabit IP ağ geçidiyle birlikte yazılır, DHCP'de geçit yazılmaz.")
        if "gw" in v:
            adres_denetle(v.get("ip", ""), v["gw"], no, {ag.get("ip", "").split("/")[0], adres("ct", no) if m.get("status") == "running" else ""})
        kalan = [x for x in str(c["net0"]).split(",") if not x.startswith(("ip=", "gw="))]
        a += ["--net0", ",".join(kalan + ["ip=" + v["ip"]] + (["gw=" + v["gw"]] if "gw" in v else []))]
        metin.append("adres %s" % ("DHCP'den alınır" if v["ip"] == "dhcp" else v["ip"]))
    if "iso" in v:
        if tur != "vm":
            raise Hata("ISO yalnız VM'e takılır.")
        cd = cd_surucu(c)
        dolu = [k for k, b in cd if b != "none"]
        if v["iso"] == "yok":
            if not dolu:
                raise Hata("%s: takılı ISO yok." % kim)
            for k in dolu:
                a += ["--" + k, "none,media=cdrom"]
            metin.append("ISO çıkarıldı")
        else:
            if v["iso"] not in ortam()["cd"]:
                raise Hata("ISO bulunamadı: %s. Listeyi yeniden okuyun." % temiz(v["iso"])[:100])
            k = (dolu or [k for k, _ in cd] or [k for k in ("ide2", "ide0", "ide1", "ide3") if k not in c] or [""])[0]
            if not k:
                raise Hata("%s: boş CD sürücüsü yeri yok." % kim)
            a += ["--" + k, v["iso"] + ",media=cdrom"]
            metin.append("ISO takıldı")
    if {"sira", "bekle", "kapan"} & set(v):
        d = sira_oku(c)
        for k, ad in (("sira", "order"), ("bekle", "up"), ("kapan", "down")):
            if k in v:
                if not re.fullmatch(r"yok|[0-9]{1,4}", v[k]) or (v[k] != "yok" and int(v[k]) > 3600):
                    raise Hata("Açılış sırası ve süreler 0 ile 3600 arasında olmalı.")
                d[ad] = -1 if v[k] == "yok" else int(v[k])
        yeni = ",".join("%s=%d" % x for x in d.items() if x[1] >= 0)
        if yeni:
            a += ["--startup", yeni]
        elif c.get("startup"):
            sil_.append("startup")
        metin.append("açılış sırası değişti")
    if "not" in v:
        kayit, _ = aciklama_ayir(c.get("description"))
        if bizim(tur, m) and not kayit:
            raise Hata("%s: KeyLab'ın kurulum kaydı okunamadı; açıklama değiştirilmedi." % kim)
        yeni = "\n\n".join(x for x in (kayit, not_coz(v["not"])) if x)
        if yeni:
            a += ["--description", yeni]
        elif c.get("description"):
            sil_.append("description")
        metin.append("açıklama değişti")
    if sil_:
        a += ["--delete", ",".join(sil_)]
    if a:
        rc, _, err = kos(KOMUT[tur][1], "set", no, *a, sure=120)
        if rc:
            raise Hata("%s: %s" % (kim, sebep(err)))
    print("%s: %s.%s" % (kim, ", ".join(metin), " Bir bölümü yeniden başlatınca geçerli olur." if bekleyen(tur, no) else ""))


# VM'in içinde koşar: $1 yeni diskin seri numarası, $2 klasör. Diski yalnız seri numarasından bulur, boş değilse dokunmaz.
# Proxmox, q35 Linux VM'inde ACPI ile canlı takmayı kapatır: takılan kart, içeride yeniden taranana kadar görünmeyebilir.
TARA = "echo 1 > /sys/bus/pci/rescan"
# Disk seri numarasıyla SCSI 0x80 sayfasından bulunur: /dev/disk/by-id adında Proxmox'un verdiği drive-scsiN yazar, seri numarası geçmez.
BAGLA = r"""set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
disk=; i=0
while :; do
  for s in /sys/block/sd*/device/vpd_pg80; do
    if grep -aqs "$1" "$s"; then d=${s%/device/vpd_pg80}; d=/dev/${d##*/}; [ ! -b "$d" ] || disk=$d; fi
  done
  [ -z "$disk" ] || break
  i=$((i + 1)); [ "$i" -le 30 ] || { echo "disk-gorunmedi:" $(lsblk -dnro NAME) >&2; exit 1; }
  [ "$i" -le 2 ] || echo 1 2>/dev/null > /sys/bus/pci/rescan || true
  sleep 1
done
[ "$(lsblk -nro NAME "$disk" | wc -l)" -eq 1 ] && [ -z "$(blkid -p "$disk" 2>/dev/null || true)" ] || { echo disk-dolu >&2; exit 1; }
mkfs.ext4 -q "$disk"
uuid=$(blkid -p -s UUID -o value "$disk")
mkdir -p "$2"
mount "$disk" "$2"
[ -z "$(tail -c 1 /etc/fstab)" ] || echo >> /etc/fstab
printf 'UUID=%s %s ext4 defaults,nofail 0 2\n' "$uuid" "$2" >> /etc/fstab
systemctl daemon-reload >/dev/null 2>&1 || true
"""


# sh -c NEREDE: her SCSI diskin seri numarası ve bağlı olduğu klasör
NEREDE = r"""for s in /sys/block/sd*/device/vpd_pg80; do
  d=${s%/device/vpd_pg80}; echo "$(tr -cd a-z0-9 < "$s") $(findmnt -nro TARGET "/dev/${d##*/}" | head -n 1)"
done"""

# sh -c ESKI sh <klasör>: silinen diskten kalan, KeyLab'ın yazdığı /etc/fstab satırını kapatır. Başkasının yazdığı ya da diski yerinde duran satıra dokunmaz.
ESKI = r"""set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
uuid=$(awk -v y="$1" '$1 !~ /^#/ && $2 == y { n++; if ($0 == $1 " " y " ext4 defaults,nofail 0 2" && $1 ~ /^UUID=[0-9a-f-]+$/) u = substr($1, 6) } END { if (n == 1) print u }' /etc/fstab)
if [ -z "$uuid" ] || [ -e "/dev/disk/by-uuid/$uuid" ] || blkid -U "$uuid" >/dev/null; then echo fstab-dolu >&2; exit 1; fi
sed -i "s/^UUID=$uuid /#&/" /etc/fstab
systemctl daemon-reload >/dev/null 2>&1 || true
"""


def disk_klasorleri(no, c):
    """{scsi1: /mnt/veri}: KeyLab'ın eklediği disklerin açık VM'deki yeri"""
    seri = {m[1]: k for k, d in c.items() if re.fullmatch(r"scsi[0-9]+", k) for m in [re.search(r",serial=(keylab[0-9a-f]{12})(?:,|$)", str(d))] if m}
    out = (icerde("vm", no, "/bin/sh", "-c", NEREDE) or "") if seri else ""
    return {seri[s]: yol for s, _, yol in (x.partition(" ") for x in out.splitlines()) if s in seri and yol.startswith("/")}


def disk_ekle(i):
    """Yeni disk. `yol=/mnt/veri`: container'da zorunlu; VM'de yalnız KeyLab'ın kurduğu ve açık olanda, biçimlendirip bağlar. Yolsuz VM diski boş gelir."""
    tur, no, m = konuk(i)
    c, v, depo, boy, kim = api_ayar(tur, no), secenek(i, "yol"), str(i.get("depo", "")), re.fullmatch(r"disk=([1-9][0-9]{0,5})", str(i.get("boyut", ""))), "%s (%s)" % (m.get("name"), no)
    if not boy:
        raise Hata("Disk boyutu anlaşılamadı.")
    hazir_mi(tur, no, m, c)
    if {"vm": "images", "ct": "rootdir"}[tur] not in depolar().get(depo, ([],))[0]:
        raise Hata("Depo etkin değil ya da %s diski tutmuyor: %s" % (tur.upper(), temiz(depo)))
    yol, deger, seri = v.get("yol", ""), "%s:%s" % (depo, boy.group(1)), "keylab" + os.urandom(6).hex()
    if tur == "ct" and not yol:
        raise Hata("Bağlanacak klasör container için gereklidir.")
    if tur == "vm" and yol and not (bizim(tur, m) and m.get("status") == "running" and yanit(no)):
        raise Hata("%s: disk yalnız KeyLab'ın kurduğu, açık ve yanıt veren VM'de klasöre bağlanır. Klasör yazmadan boş disk ekleyebilirsiniz." % kim)
    if yol:
        if not re.fullmatch(r"/(?:mnt|srv|opt|media|data|home|var/lib)(?:/[A-Za-z0-9_][A-Za-z0-9._-]{0,60}){1,4}", yol):
            raise Hata("Klasör /mnt/veri gibi olmalı (/mnt, /srv, /opt, /media, /data, /home ya da /var/lib altında).")
        if any(yol == e or yol.startswith(e + "/") or e.startswith(yol + "/") for e in (net_ayir(d).get("mp", "") for k, d in c.items() if re.fullmatch(r"mp[0-9]+", k)) if e):
            raise Hata("%s: bu klasöre zaten bir disk bağlı." % kim)
        if m.get("status") == "running" and (icerde(tur, no, "ls", "-A", yol) or "").strip():           # üstüne bağlanınca içindekiler görünmez olur
            raise Hata("%s: %s klasörü boş değil; boş ya da olmayan bir klasör yazın." % (kim, yol))
        if tur == "vm" and (icerde(tur, no, "findmnt", "-n", yol) or (icerde(tur, no, "findmnt", "--fstab", "-n", yol) and vm_betik(no, 60, ESKI, yol))):
            raise Hata("%s: bu klasöre zaten bir disk bağlı." % kim)
        deger += ",mp=%s,backup=1" % yol if tur == "ct" else ",discard=on,serial=" + seri
    yarim = "%s: disk eklendi (%s) ama klasöre bağlanamadı: %s. VM'i yeniden başlatıp aynı boyut ve klasörle yeniden deneyin; bu disk kullanılır."
    for k in sorted(c) if yol and tur == "vm" else ():                                 # önceki denemeden bağlanmadan kalan disk; dolu olanı betik reddeder
        eski = re.fullmatch(re.escape(depo) + r":[^,]+,(?:.*,)?serial=(keylab[0-9a-f]{12})(?:,.*)?", str(c[k])) if re.fullmatch(r"scsi[0-9]+", k) else None
        if not eski or not re.search(r",size=%sG(?:,|$)" % boy.group(1), str(c[k])):
            continue
        hata = vm_betik(no, 600, BAGLA, eski.group(1), yol)
        if not hata:
            print("%s: önceki denemeden kalan %s GB disk (%s) %s klasörüne bağlandı." % (kim, boy.group(1), k, yol))
            return
        if hata != VM_NEDEN["disk-dolu"]:
            raise Yarim(yarim % (kim, k, hata))
    ad = next((k for k in ("%s%d" % ("mp" if tur == "ct" else "scsi", n) for n in range(0 if tur == "ct" else 1, 31)) if k not in c), "")
    if not ad:
        raise Hata("%s: yeni disk için yer yok." % kim)
    rc, _, err = kos(KOMUT[tur][1], "set", no, "--" + ad, deger, sure=3600)
    if rc:
        raise Hata("%s: disk eklenemedi: %s" % (kim, sebep(err)))
    hata = vm_betik(no, 600, BAGLA, seri, yol) if yol and tur == "vm" else ""
    if hata:
        raise Yarim(yarim % (kim, ad, hata))
    print("%s: %s GB disk eklendi (%s).%s" % (kim, boy.group(1), ad, " %s klasöründe." % yol if yol else " VM'in içinde boş bir disk olarak görünür; biçimlendirip bağlamak size kalmış."))


def oz_disk(tur, no, c, kim, ad):
    """→ diskin birimi (depo:ad); başkasının diski ya da snapshot'ta geçen disk değilse"""
    birim = str(c[ad]).split(",")[0]
    if not re.search(r"[:/](?:vm|subvol)-%s-" % no, birim):
        raise Hata("%s: %s bu konuğun kendi diski değil, dokunulmadı." % (kim, ad))
    parcalar = re.split(r"^\[", ayar_dosyasi(tur, no), flags=re.M)[1:]
    gecen = next((x.split("]")[0] for x in parcalar if re.search(r"[:\s]%s(?:,|\s|$)" % re.escape(birim), x)), "")
    if gecen:
        raise Hata("%s: %s snapshot'ı bu diski kullanıyor; önce onu silin." % (kim, temiz(gecen)[:40]))
    return birim


# sh -c EKBUYUT sh <seri no> <yeni GB>: bölümsüz ek diskin dosya sistemini, VM yeni boyutu görünce büyütür
EKBUYUT = r"""set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
ad=
for s in /sys/block/sd*/device/vpd_pg80; do
  if grep -aqs "$1" "$s"; then ad=${s%/device/vpd_pg80}; ad=${ad##*/}; fi
done
[ -n "$ad" ] || { echo disk-yok >&2; exit 1; }
i=0
while [ "$(cat "/sys/block/$ad/size")" -lt $(($2 * 2097152)) ]; do
  i=$((i + 1)); [ "$i" -le 15 ] || { echo boyut-gorunmedi >&2; exit 1; }
  echo 1 > "/sys/block/$ad/device/rescan"; sleep 1
done
resize2fs "/dev/$ad" >/dev/null 2>&1 || { echo fs-buyumedi >&2; exit 1; }
"""


def disk_buyut(i):
    """`disk=scsi1 gb=5 yeni=10`: ek diski büyütür. KeyLab'ın bağladığı diskte dosya sistemi de büyür; yalnız o adım kaldıysa yeni = gb ile yinelenir."""
    tur, no, m = konuk(i)
    c, v, kim = api_ayar(tur, no), secenek(i, "disk", "gb", "yeni"), "%s (%s)" % (m.get("name"), no)
    hazir_mi(tur, no, m, c)
    d = next((d for d in ek_diskler(tur, c) if d["name"] == v.get("disk")), None)
    if not d or str(d["size"]) != v.get("gb"):
        raise Hata("%s: bu disk bulunamadı ya da değişmiş. Listeyi yeniden okuyun." % kim)
    if not re.fullmatch(r"[1-9][0-9]{0,5}", v.get("yeni", "")):
        raise Hata("Disk boyutu anlaşılamadı.")
    ad, yeni = d["name"], int(v["yeni"])
    yer = disk_klasorleri(no, c).get(ad, "") if tur == "vm" and bizim(tur, m) and m.get("status") == "running" and yanit(no) else ""
    if yeni < d["size"] or (yeni == d["size"] and not yer):
        raise Hata("Disk yalnız büyütülebilir; şimdi %d GB." % d["size"])
    if yeni > d["size"]:
        rc, _, err = kos(KOMUT[tur][1], "resize", no, ad, "%dG" % yeni, sure=3600)
        if rc:
            raise Hata("%s: disk büyütülemedi: %s" % (kim, sebep(err)))
    if yer:
        hata = vm_betik(no, 300, EKBUYUT, re.search(r"serial=(keylab[0-9a-f]{12})", str(c[ad])).group(1), str(yeni))
        if hata:
            raise Yarim("%s: disk (%s) %d GB oldu ama %s büyümedi: %s. VM'i yeniden başlatıp aynı boyutla yeniden deneyin." % (kim, ad, yeni, temiz(yer), hata))
    print("%s: %s %d GB oldu.%s" % (kim, ad, yeni, " %s büyüdü." % temiz(yer) if yer else " VM'in içindeki dosya sistemi kendiliğinden büyümez." if tur == "vm" else ""))


def disk_tasi(i):
    """`disk=scsi0 gb=80` + depo: konuğun diskini (açılış diski de olur) başka depoya taşır. VM açıkken de taşınır."""
    tur, no, m = konuk(i)
    c, v, depo, kim = api_ayar(tur, no), secenek(i, "disk", "gb"), str(i.get("depo", "")), "%s (%s)" % (m.get("name"), no)
    hazir_mi(tur, no, m, c)
    d = next((d for d in ek_diskler(tur, c) + acilis_diski(tur, c) if d["name"] == v.get("disk")), None)
    if not d or str(d["size"]) != v.get("gb"):
        raise Hata("%s: bu disk bulunamadı ya da değişmiş. Listeyi yeniden okuyun." % kim)
    ad = d["name"]
    if depo == d["store"]:
        raise Hata("%s: disk zaten bu depoda." % kim)
    if {"vm": "images", "ct": "rootdir"}[tur] not in depolar().get(depo, ([],))[0]:
        raise Hata("Depo etkin değil ya da %s diski tutmuyor: %s" % (tur.upper(), temiz(depo)))
    if tur == "ct" and m.get("status") != "stopped":
        raise Hata("%s açık. Önce kapatın." % kim)
    birim = oz_disk(tur, no, c, kim, ad)
    if tur == "vm":
        klasor = any(s.get("storage") == depo and s.get("type") in ("dir", "nfs", "cifs") for s in api("/nodes/%s/storage" % dugum()))
        rc, _, err = kos("qm", "disk", "move", no, ad, depo, "--delete", "1", *(["--format", "qcow2"] if klasor else []), sure=UZUN)     # dosya deposunda snapshot yalnız qcow2 ile alınır
    else:
        rc, _, err = kos("pct", "move-volume", no, ad, depo, "--delete", "1", sure=UZUN)
    yc = api_ayar(tur, no)
    if str(yc.get(ad, "")).split(":")[0] != depo:
        raise Hata("%s: disk taşınamadı, eski yerinde duruyor: %s" % (kim, sebep(err)))
    print("%s: %s %s deposuna taşındı." % (kim, ad, depo))
    kalan = next((k for k, x in yc.items() if str(x).split(",")[0] == birim), "")
    if rc or kalan:
        print("UYARI: eski kopya silinemedi%s: %s deposunda yer tutuyor." % (" (%s)" % kalan if kalan else "", d["store"]))


def disk_sil(i):
    """`disk=scsi1 gb=500`: kapalı konuğun ek diskini içindekilerle siler. Boyut, liste okunduktan sonra yerine başka disk gelmediğini gösterir."""
    tur, no, m = konuk(i)
    c, v, kim, komut = api_ayar(tur, no), secenek(i, "disk", "gb"), "%s (%s)" % (m.get("name"), no), KOMUT[tur][1]
    hazir_mi(tur, no, m, c)
    ad = v.get("disk", "")
    try:
        ana = ana_disk(tur, c)[0]
    except Hata:
        raise Hata("%s: açılış diski anlaşılamadı; hiçbir şey silinmedi." % kim)
    d = next((d for d in ek_diskler(tur, c) if d["name"] == ad), None)
    if ad == ana or not d or str(d["size"]) != v.get("gb"):
        raise Hata("%s: bu disk bulunamadı ya da değişmiş. Listeyi yeniden okuyun." % kim)
    if m.get("status") != "stopped":
        raise Hata("%s açık. Önce kapatın." % kim)
    birim = oz_disk(tur, no, c, kim, ad)
    if tur == "vm":
        rc, _, err = kos("qm", "unlink", no, "--idlist", ad, "--force", "1", sure=3600)
    else:                                                                           # pct önce ayırır, disk unusedN olur
        rc, _, err = kos("pct", "set", no, "--delete", ad, sure=300)
        bos = next((k for k, d in api_ayar(tur, no).items() if re.fullmatch(r"unused[0-9]+", k) and str(d).split(",")[0] == birim), "") if not rc else ""
        if bos:
            rc, _, err = kos("pct", "set", no, "--delete", bos, sure=3600)
    kalan = next((k for k, d in api_ayar(tur, no).items() if str(d).split(",")[0] == birim), "")
    if rc or kalan:
        raise Hata("%s: disk silinemedi%s: %s" % (kim, " (%s olarak duruyor)" % kalan if kalan else "", sebep(err)))
    print("%s: %s silindi (%s GB)." % (kim, ad, d["size"]))


def ag_alani(v, simdi=""):
    """İstekteki köprü ve VLAN → (köprü, VLAN ya da boş)"""
    ag, vlan = v.get("ag", simdi), v.get("vlan", "yok")
    if ag != simdi and ag not in kopruler():
        raise Hata("Ağ köprüsü bulunamadı: %s. Listeyi yeniden okuyun." % temiz(ag)[:40])
    if vlan != "yok" and not (re.fullmatch(r"[1-9][0-9]{0,3}", vlan) and int(vlan) <= 4094):
        raise Hata("VLAN 1-4094 arasında olmalı.")
    return ag, "" if vlan == "yok" else vlan


def kart_bul(v, c, kim):
    """MAC, liste okunduktan sonra yerine başka kart gelmediğini gösterir."""
    k = next((k for k in ag_kartlari(c) if k["name"] == v.get("kart")), None)
    if not k or not k["mac"] or k["mac"] != v.get("mac"):
        raise Hata("%s: bu ağ kartı bulunamadı ya da değişmiş. Listeyi yeniden okuyun." % kim)
    return k


def kart_yaz(tur, no, m, kim, metin, *a):
    rc, _, err = kos(KOMUT[tur][1], "set", no, *a, sure=120)
    if rc:
        raise Hata("%s: %s" % (kim, sebep(err)))
    print("%s: %s.%s" % (kim, metin, " Yeniden başlatınca geçerli olur." if m.get("status") == "running" and bekleyen(tur, no) else ""))


def kart_ekle(i):
    """`ag=vmbr1 vlan=20`; container'da isteğe bağlı `ip=dhcp` ya da `ip=10.0.0.5/24` (ek kartta ağ geçidi yazılmaz)."""
    tur, no, m = konuk(i)
    v, c, kim = secenek(i, "ag", "vlan", "ip"), api_ayar(tur, no), "%s (%s)" % (m.get("name"), no)
    hazir_mi(tur, no, m, c)
    ag, vlan = ag_alani(v)
    if not ag:
        raise Hata("Ağ köprüsünü seçin.")
    if "ip" in v and tur == "vm":
        raise Hata("VM'in adresi içinden ayarlanır.")
    if v.get("ip", "dhcp") != "dhcp":
        adres_denetle(v["ip"], "", no)
    yer = next((n for n in range(32) if "net%d" % n not in c), None)
    if yer is None:
        raise Hata("%s: boş ağ kartı yeri yok." % kim)
    adlar = {net_ayir(d).get("name") for k, d in c.items() if k.startswith("net")}
    bas = "virtio" if tur == "vm" else "name=" + next("eth%d" % n for n in range(33) if "eth%d" % n not in adlar)
    kart_yaz(tur, no, m, kim, "net%d eklendi (%s%s)" % (yer, ag, ", VLAN " + vlan if vlan else ""), "--net%d" % yer, ",".join([bas, "bridge=" + ag] + (["tag=" + vlan] if vlan else []) + (["ip=" + v["ip"]] if "ip" in v else [])))
    if tur == "vm":
        if bizim(tur, m) and m.get("status") == "running" and yanit(no):
            vm_betik(no, 30, TARA)                                                     # olmazsa kart yeniden başlatınca görünür
        print("Kart VM'in içinde ayrıca ayarlanmalı; adresini kendiliğinden almayabilir. İçeride görünmüyorsa VM'i yeniden başlatın.")
    elif v.get("ip") == "dhcp" and m.get("status") == "running":
        print("Adres gelmezse container'ı yeniden başlatın.")


def kart_ayarla(i):
    """`kart=net0 mac=… ag=vmbr1 vlan=20|yok bagli=1|0`: yazılmayan değişmez; kartın öbür ayarları (MAC, adres, güvenlik duvarı, hız sınırı) korunur."""
    tur, no, m = konuk(i)
    v, c, kim = secenek(i, "kart", "mac", "ag", "vlan", "bagli"), api_ayar(tur, no), "%s (%s)" % (m.get("name"), no)
    hazir_mi(tur, no, m, c)
    k = kart_bul(v, c, kim)
    ag, vlan = ag_alani({"vlan": str(k["vlan"] or "yok"), **v}, k["bridge"])
    if v.get("bagli", "1") not in ("0", "1"):
        raise Hata("İstek anlaşılamadı.")
    bagli = v["bagli"] == "1" if "bagli" in v else k["up"]
    if (ag, vlan, bagli) == (k["bridge"], str(k["vlan"] or ""), k["up"]):
        raise Hata("Değişecek bir şey yok.")
    kalan = [x for x in str(c[k["name"]]).split(",") if not x.startswith(("bridge=", "tag=", "link_down="))]
    kart_yaz(tur, no, m, kim, "%s %s%s%s" % (k["name"], ag, ", VLAN " + vlan if vlan else "", "" if bagli else ", bağlantısı kesik"), "--" + k["name"],
             ",".join(kalan + (["bridge=" + ag] if ag else []) + (["tag=" + vlan] if vlan else []) + ([] if bagli else ["link_down=1"])))


def kart_sil(i):
    """`kart=net1 mac=…`"""
    tur, no, m = konuk(i)
    v, c, kim = secenek(i, "kart", "mac"), api_ayar(tur, no), "%s (%s)" % (m.get("name"), no)
    hazir_mi(tur, no, m, c)
    k = kart_bul(v, c, kim)
    kart_yaz(tur, no, m, kim, "%s silindi" % k["name"], "--delete", k["name"])


ICERIK = ["backup", "iso", "vztmpl", "images", "rootdir"]
DEPO_TUR = {"nfs": ("nfs", "sunucu", "yol"), "smb": ("cifs", "sunucu", "paylasim", "kullanici"), "klasor": ("dir", "yol")}
SISTEM = {"bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "proc", "root", "run", "sbin", "sys", "tmp", "usr", "var"}      # depo klasörü olamaz


def icerik_coz(metin):
    icerik = metin.split(",")
    if len(set(icerik)) != len(icerik) or not set(icerik) <= set(ICERIK):
        raise Hata("Deponun neyi tutacağını seçin.")
    return icerik


def bagli_yer(yol):
    """Yolun üstünde durduğu bağlama noktası; kök diskteyse boş."""
    noktalar = [s.split()[1] for s in oku_dosya("/proc/mounts").splitlines() if len(s.split()) > 1]
    return max((n for n in noktalar if n != "/" and (yol + "/").startswith(n + "/")), key=len, default="")


def yeni_depo_adi(ad):
    """→ var olan depoların ayarları"""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,38}[A-Za-z0-9]", ad):
        raise Hata("Depo adı harfle başlamalı; 2-40 karakter, harf, rakam, nokta, - ve _.")
    ayarlar = depo_ayarlari()
    if ad in ayarlar:
        raise Hata("%s adında bir depo zaten var." % ad)
    return ayarlar


def depo_denetle(i, parolali=False):
    """`tur=nfs ad=nas sunucu=192.168.1.5 yol=/yedek icerik=backup,iso`; smb'de `paylasim=` ve isteğe bağlı `kullanici=`, klasor'de yalnız `yol=`. → (ad, yazılacak yer, pvesm argümanları)"""
    v = secenek(i, "tur", "ad", "sunucu", "yol", "paylasim", "kullanici", "icerik")
    tur, ad = v.get("tur", "nfs"), v.get("ad", "")
    if tur not in DEPO_TUR:
        raise Hata("Depo türü nfs, smb ya da klasor olmalı.")
    fazla = set(v) - {"tur", "ad", "icerik", *DEPO_TUR[tur][1:]}
    if fazla:
        raise Hata("İstek anlaşılamadı: %s" % ", ".join(sorted(fazla)))
    ayarlar = yeni_depo_adi(ad)
    if "sunucu" in DEPO_TUR[tur] and not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", v.get("sunucu", "")):
        raise Hata("%s sunucusu 192.168.1.5 ya da nas.ev gibi olmalı." % tur.upper())
    if "yol" in DEPO_TUR[tur] and not re.fullmatch(r"(?:/[A-Za-z0-9_][A-Za-z0-9._-]{0,80}){1,10}", v.get("yol", "")):
        raise Hata("Klasör /mnt/disk1 gibi olmalı." if tur == "klasor" else "Paylaşılan klasör /volume1/yedek gibi olmalı.")
    icerik = ["--content", ",".join(icerik_coz(v.get("icerik", "")))]
    if tur == "nfs":
        return ad, "%s:%s" % (v["sunucu"], v["yol"]), ["nfs", ad, "--server", v["sunucu"], "--export", v["yol"], *icerik]
    if tur == "smb":
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.$-]{0,79}", v.get("paylasim", "")):
            raise Hata("Paylaşım adı yedek gibi olmalı: harf, rakam, nokta, -, _ ve $. Boşluk ve / kullanılamaz.")
        kullanici = v.get("kullanici", "")
        if kullanici and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}", kullanici):
            raise Hata("SMB kullanıcı adı geçersiz.")
        if bool(kullanici) != parolali:
            raise Hata("SMB kullanıcısı varsa parolası terminalde sorulur (storage_add_smb); yoksa storage_add kullanılır.")
        return ad, "//%s/%s" % (v["sunucu"], v["paylasim"]), ["cifs", ad, "--server", v["sunucu"], "--share", v["paylasim"], *(["--username", kullanici] if kullanici else []), *icerik]
    yol = v["yol"]
    if yol.split("/")[1] in SISTEM or ((yol + "/").startswith("/mnt/pve/") and not any(s.startswith("/dev/") and s.split()[1] == yol for s in oku_dosya("/proc/mounts").splitlines())):      # hazırlanmış disk yeniden eklenebilir
        raise Hata("%s sistem klasörüdür, depo olamaz. /mnt/disk1 gibi bir klasör yazın." % yol)
    if not os.path.isdir(KOK + yol):
        raise Hata("Sunucuda %s klasörü yok. Diski önce bu klasöre bağlayın." % yol)
    if os.path.realpath(KOK + yol) != os.path.realpath(KOK or "/").rstrip("/") + yol:
        raise Hata("%s başka bir klasöre bağlantı (symlink). Asıl klasörü yazın." % yol)
    esi = next((a for a, c in ayarlar.items() if str(c.get("path") or "").rstrip("/") == yol), "")
    if esi:
        raise Hata("%s klasörü zaten %s deposu." % (yol, esi))
    nokta = bagli_yer(yol)                                                            # disk takılı değilken Proxmox kök diske yazmasın
    return ad, yol, ["dir", ad, "--path", yol, *icerik, *(["--is_mountpoint", nokta] if nokta else [])]


def depo_ekle(i, parolali=False):
    """Bağlanamazsa Proxmox eklemeyi geri alır. SMB parolası pvesm'in stdin'inden geçer; komut satırında görünmez."""
    ad, yer, arg = depo_denetle(i, parolali)
    parola = str(i.get("parola") or "")
    if parolali and not (1 <= len(parola) <= 200 and parola.isprintable()):
        raise Hata("Parola boş olamaz; en çok 200 karakter.")
    rc, _, err = kos("pvesm", "add", *arg, *(["--password"] if parolali else []), stdin=parola + "\n" if parolali else "", sure=180)
    if rc and re.search(r"NT_STATUS_(ACCESS_DENIED|LOGON_FAILURE)", err):
        raise Hata("%s eklenemedi: SMB sunucusu girişi reddetti. Kullanıcı adını, parolayı ve paylaşım iznini denetleyin." % ad)
    if rc:
        raise Hata("%s eklenemedi: %s" % (ad, sebep(err)))
    if ad not in depolar():
        raise Hata("%s eklendi ama etkin değil. Sunucuyu ve paylaşım iznini denetleyin; gerekirse depoyu kaldırın." % ad)
    print("Depo eklendi: %s (%s)." % (ad, yer))
    if arg[0] == "dir" and "--is_mountpoint" not in arg:
        print("UYARI: %s ayrı bir diskte değil; buraya yazılanlar Proxmox'un kök diskini doldurur." % yer)


def depo_bul(v):
    c = depo_ayarlari().get(v.get("ad", ""))
    if not c or not DEPO.fullmatch(v["ad"]):
        raise Hata("Böyle bir depo yok. \"Sunucudan oku\" deyip yeniden deneyin.")
    return v["ad"], c


def depo_serbest(ad, ne):
    """Depoya bağlı bir şey varsa durur."""
    kullanan = sorted(depo_kullananlar().get(ad, ()), key=int)
    if kullanan:
        raise Hata("%s %s: %s numaralı makinenin diski, ISO'su ya da snapshot'ı bu depoda." % (ad, ne, ", ".join(kullanan[:10])))
    zaman_serbest(ad, ne)


def zaman_serbest(ad, ne):
    if any(z["store"] == ad for z in zamanlar()):
        raise Hata("%s %s: zamanlanmış bir yedek bu depoya yazıyor. Önce zamanlamayı silin." % (ad, ne))


def depo_ayarla(i):
    """`ad=nas icerik=backup,iso acik=1`: yazılmayan değişmez. KeyLab'ın tanımadığı içerik türleri korunur."""
    v = secenek(i, "ad", "icerik", "acik")
    ad, c = depo_bul(v)
    if len(v) < 2 or v.get("acik", "1") not in ("0", "1"):
        raise Hata("Değişecek bir şey yok.")
    arg = []
    if "icerik" in v:
        yeni, eski = icerik_coz(v["icerik"]), depo_turleri(c)
        kalkan = {GENEL.get(t, t) for t in eski} & set(ICERIK) - set(yeni)
        if kalkan & {"images", "rootdir", "iso"}:
            depo_serbest(ad, "değişmedi")
        if "backup" in kalkan:
            zaman_serbest(ad, "değişmedi")
        arg += ["--content", ",".join([t for t in eski if GENEL.get(t, t) in yeni or GENEL.get(t, t) not in ICERIK] + [t for t in yeni if t not in {GENEL.get(x, x) for x in eski}])]
    if "acik" in v:
        if v["acik"] == "0":
            depo_serbest(ad, "kapatılmadı")
        arg += ["--disable", "1" if v["acik"] == "0" else "0"]
    rc, _, err = kos("pvesm", "set", ad, *arg, sure=180)
    if rc:
        raise Hata("%s değişmedi: %s" % (ad, sebep(err)))
    print("%s: kaydedildi." % ad)
    if v.get("acik") == "1" and ad not in depolar():
        raise Yarim("%s açıldı ama etkin değil; deponun sunucusuna ya da diskine ulaşılamıyor." % ad)


def depo_kaldir(i):
    """`ad=nas`: yalnız Proxmox'taki kayıt silinir, dosyalar durur."""
    ad, c = depo_bul(secenek(i, "ad"))
    if ad == "local":
        raise Hata("local, Proxmox'un kendi deposudur; kaldırılsa da kendiliğinden geri gelir.")
    depo_serbest(ad, "kaldırılmadı")
    bosta_mi()
    rc, _, err = kos("pvesm", "remove", ad)
    if rc:
        raise Hata("%s kaldırılamadı: %s" % (ad, sebep(err)))
    if ad in depo_ayarlari():
        raise Hata("%s Proxmox'ta duruyor; kaldırılamadı." % ad)
    print("Depo kaldırıldı: %s. İçindeki dosyalara dokunulmadı." % ad)
    yol = "/mnt/pve/" + ad
    if c.get("type") in ("nfs", "cifs") and bagli_yer(yol) == yol:                    # Proxmox bağlantıyı açık bırakır; yanıt vermeyen sunucuda beklememek için -l -c
        try:
            rc = kos("umount", "-l", "-c", yol)[0]
        except Hata:
            rc = 1
        if rc:
            print("UYARI: %s hâlâ bağlı; sunucu yeniden başlayınca ayrılır." % yol)


DISK = re.compile(r"/dev/(?:(?:[hsv]|xv)d[a-z]+|nvme[0-9]+n[0-9]+)")
DISK_TUR = {"ext4": ("directory", "--device", "--filesystem", "ext4"), "lvmthin": ("lvmthin", "--device"), "zfs": ("zfs", "--devices", "--raidlevel")}
ZFS_PAY = 16 * 1024 ** 2                                                             # zpool, boyutu bundan çok farklı diskleri aynalamaz


def aygit(yol):
    """/dev/disk/by-id/… gibi bağlantıların gösterdiği asıl aygıt"""
    return os.path.realpath(KOK + yol)[len(os.path.realpath(KOK or "/").rstrip("/")):]


def diskteki(disk, yol):
    """yol, diskin kendisi ya da bir bölümü mü"""
    return bool(re.fullmatch(re.escape(disk) + ("(?:p[0-9]+)?" if disk[-1].isdigit() else "[0-9]*"), yol))


def mesgul(disk):
    """Çekirdek diski ya da bir bölümünü kullanıyorsa (bağlı, LVM, ZFS, RAID, takas) O_EXCL ile açılamaz."""
    try:
        os.close(os.open(KOK + disk, os.O_RDONLY | os.O_EXCL))
        return False
    except OSError:
        return True


def acilista_baglanan():
    """[(aygıt, klasör)]: disk şu an bağlı olmasa da (bozuk açılış) hangi klasöre ait olduğunu gösterir."""
    r = [s.split()[:2] for s in oku_dosya("/etc/fstab").splitlines() if len(s.split()) > 1 and not s.startswith("#")]
    for yol in glob.glob(KOK + "/etc/systemd/system/*.mount"):
        v = dict(re.findall(r"^(What|Where)=(.+)$", oku_dosya(yol[len(KOK):]), re.M))
        r.append([v.get("What", ""), v.get("Where", "")])
    r = [(re.sub(r"^(UUID|LABEL|PARTUUID|PARTLABEL)=", lambda m: "/dev/disk/by-%s/" % m.group(1).lower(), a.replace('"', "")), y) for a, y in r]
    return [(aygit(a), y) for a, y in r if a.startswith("/dev/") and y.startswith("/")]


def zfs_aygitlari():
    """[(aygıt, havuz)]; ZFS yoksa boş"""
    try:
        rc, out, _ = kos("zpool", "list", "-vHPL")
    except Hata:
        return []
    r, havuz = [], ""
    for s in out.splitlines() if not rc else ():
        ad = (s.split() or [""])[0]
        if s[:1].strip():
            havuz = ad
        elif ad.startswith("/dev/"):
            r.append((aygit(ad), havuz))
    return r


def zfs_havuzlari(diskler_):
    """Havuzların sağlığı ve sorunlu diskleri. Metin okunur: JSON çıktısı yalnız ZFS 2.3 ve sonrasında var. Okunamazsa None."""
    try:
        rc, out, _ = kos("zpool", "status", "-PLp")
        rc2, out2, _ = kos("zpool", "status", "-gPLp")                                # aynı satırlar, yol yerine numara: yerinde olmayan diski de gösterir
    except Hata:
        return None
    if rc:
        return None
    r, bolum, satirlar, nolar = [], "", out.splitlines(), out2.splitlines()
    nolar = nolar if not rc2 and len(nolar) == len(satirlar) else satirlar
    kok = {p[0].split("/")[0] for p in map(str.split, oku_dosya("/proc/mounts").splitlines()) if p[1:3] == ["/", "zfs"]}
    for s, n in zip(satirlar, nolar):
        m = re.match(r" *(pool|state|scan|errors): *(.*)", s)
        if m and m[1] == "pool":
            r.append({"name": temiz(m[2]), "state": "", "resilver": -1, "lost": False, "root": m[2] in kok, "need": 0, "bad": []})
            bolum = ""
        elif not r:
            continue
        elif m and m[1] == "state":
            r[-1]["state"] = temiz(m[2])
        elif m and m[1] == "scan":
            r[-1]["resilver"] = 0 if m[2].startswith("resilver in progress") else -1
        elif m:
            r[-1]["lost"] = bool(re.match(r"[0-9]+ data error|Permanent errors", m[2]))
        elif r[-1]["resilver"] == 0 and re.search(r"([0-9.]+)% done", s):
            r[-1]["resilver"] = int(float(re.search(r"([0-9.]+)% done", s)[1]))
        elif re.match(r"\t(?:logs|cache|spares|special|dedup)\s*$", s):
            bolum = s.strip()
        elif re.match(r"\t +(?:/|[0-9]+ )", s):                                         # yalnız diskler; mirror-0 gibi gruplar değil
            a = s.split()
            durum, hata = (a[1:2] or [""])[0], sum(int(x) for x in a[2:5] if x.isdigit())
            yol = a[a.index("was") + 1] if "was" in a[:-1] else a[0]
            orada = a[0].startswith("/") and durum not in ("UNAVAIL", "REMOVED")      # yerinde olmayan diskin eski adı başka diske geçmiş olabilir
            d = next((d for d in diskler_ or [] if diskteki(d["path"], aygit(yol))), None) if orada else None
            if d and not bolum:
                r[-1]["need"] = min(r[-1]["need"] or d["bytes"], d["bytes"])
            if durum in ("ONLINE", "AVAIL", "INUSE") and not hata:
                continue
            no = n.split()[0] if bolum not in ("cache", "spares") else ""
            r[-1]["bad"].append({"path": temiz(yol), "state": temiz(durum), "errors": hata, "disk": d["path"] if d else "", "guid": no if re.fullmatch(r"[0-9]{1,20}", no) else ""})
    return r


def hazir_depo(c, diskler_):
    """Depo, diskini tek başına kullanıyorsa (Hazırla'nın kurduğu düzen) → (diskler, içinde kalan birimler); değilse None. Sistemin paylaştığı depo buraya girmez."""
    tur, yol = c.get("type"), str(c.get("path") or "").rstrip("/")
    if tur == "dir" and re.fullmatch(r"/mnt/pve/[^/]+", yol) and os.path.exists(KOK + "/etc/systemd/system/mnt-pve-%s.mount" % yol[9:].replace("-", "\\x2d")):
        yer, kalan = yol, []
    elif tur == "lvmthin":
        yer, havuz = str(c.get("vgname")), str(c.get("thinpool"))
        rc, out, err = kos("lvs", "--noheadings", "--separator", ",", "-o", "lv_name,pool_lv", yer)
        if rc:
            raise Hata("LVM bilgisi okunamadı: %s" % sebep(err))
        birimler = [s.strip().split(",") for s in out.splitlines() if s.strip()]
        if any(ad != havuz and ic != havuz for ad, ic in birimler):
            return None
        kalan = [ad for ad, _ in birimler if ad != havuz]
    elif tur == "zfspool" and "/" not in str(c.get("pool")):
        yer = str(c["pool"])
        rc, out, err = kos("zfs", "list", "-H", "-o", "name", "-r", yer)
        if rc:
            raise Hata("ZFS bilgisi okunamadı: %s" % sebep(err))
        kalan = [s.strip() for s in out.splitlines() if s.strip() not in ("", yer)]
        if any(not re.fullmatch(r"(?:vm|base|subvol|basevol)-[0-9]+-.+", k[len(yer) + 1:]) for k in kalan):
            return None
    else:
        return None
    yollar = [d["path"] for d in diskler_ if yer in d["where"]]
    return (yollar, kalan) if yollar else None


def depolar_diskleriyle(diskler_):
    """Genel bakış listesi; `disks` yalnız diskiyle birlikte silinebilecek depoda dolu"""
    ayarlar, r = {}, depo_listesi()
    try:
        ayarlar = depo_ayarlari()
    except Hata:
        pass
    for s in r:
        try:
            s["disks"] = (hazir_depo(ayarlar.get(s["name"], {}), diskler_ or []) or ([], []))[0]
        except Hata:
            s["disks"] = []
    return r


def depo_yok_et(i):
    """`ad=disk1 yedek=3`: depoyu, içindekileri ve diskini siler. Proxmox içinde ne olduğuna bakmadan sildiği için her şey önceden denetlenir; yedek: kullanıcının gördüğü sayı."""
    v = secenek(i, "ad", "yedek")
    ad, c = depo_bul(v)
    depo_serbest(ad, "silinmedi")
    bosta_mi()
    if ad not in depolar():
        raise Hata("%s etkin değil; içinde ne olduğu görülemediği için silinmedi." % ad)
    onceki = sunucu_diskleri(False)
    yollar, kalan = hazir_depo(c, onceki) or ([], [])
    if not yollar:
        raise Hata("%s diskini tek başına kullanmıyor; diskiyle birlikte silinemez." % ad)
    icerik = api("/nodes/%s/storage/%s/content" % (dugum(), ad))
    kalan = sorted({k.split("/")[-1] for k in kalan + [str(x.get("volid", "")) for x in icerik if x.get("content") in ("images", "rootdir")]})
    if kalan:
        raise Hata("%s silinmedi: içinde makine diski duruyor (%s)." % (ad, ", ".join(temiz(k) for k in kalan[:10])))
    yedek = [x for x in icerik if x.get("content") == "backup"]
    if any(tam(x.get("protected")) for x in yedek):
        raise Hata("%s silinmedi: içinde korumalı yedek var. Önce korumasını kaldırın." % ad)
    if str(len(yedek)) != v.get("yedek"):
        raise Hata("%s deposunda şimdi %d yedek var, listede farklıydı. \"Sunucudan oku\" deyip yeniden bakın." % (ad, len(yedek)))
    kok = str(c.get("path") or c.get("vgname") or c.get("pool")).rstrip("/")
    esi = sorted(a for a, x in depo_ayarlari().items() if a != ad and (x.get("vgname") == kok or str(x.get("pool") or "").split("/")[0] == kok or (str(x.get("path") or "") + "/").startswith(("" if c["type"] == "dir" else "/") + kok + "/")))
    if esi:
        raise Hata("%s silinmedi: aynı diski %s deposu da kullanıyor." % (ad, ", ".join(esi)))
    klasor = kok if c["type"] == "dir" else "/" + kok
    for yol in glob.glob(KOK + "/etc/pve/qemu-server/*.conf") + glob.glob(KOK + "/etc/pve/lxc/*.conf"):
        if c["type"] != "lvmthin" and re.search(r"^[^#\n].*[ =:]%s(?:[/,]|$)" % re.escape(klasor), oku_dosya(yol[len(KOK):]), re.M):
            raise Hata("%s silinmedi: %s numaralı makine %s klasörünü kullanıyor." % (ad, os.path.basename(yol)[:-5], klasor))
    uc = {"dir": "directory/" + kok.split("/")[-1], "lvmthin": "lvmthin/" + str(c.get("thinpool")), "zfspool": "zfs/" + kok}[c["type"]]
    rc, out, err = kos("pvesh", "delete", "/nodes/%s/disks/%s" % (dugum(), uc), *(["--volume-group", kok] if c["type"] == "lvmthin" else []), "--cleanup-config", "1", "--cleanup-disks", "1", sure=1800)
    for _ in range(4):
        dolu = [d["path"] for d in sunucu_diskleri(False) if d["path"] in yollar and d["used"]]
        if rc or not dolu:
            break
        time.sleep(1)
    duruyor = ad in depo_ayarlari()
    if not duruyor and not dolu:
        print("Depo diskiyle birlikte silindi: %s. Artık boş: %s." % (ad, ", ".join(yollar)))
        return
    neden = (re.findall(r"^TASK ERROR: (.+)$", out + "\n" + err, re.M) or [sebep(err if err.strip() else out)])[-1][:300].rstrip(".")
    if duruyor and ad in depolar():
        raise Hata("%s silinemedi: %s. Depo duruyor." % (ad, neden))
    raise Yarim("%s silinirken kaldı: %s. Depo kaydı %s, disk %s." % (ad, neden, "duruyor" if duruyor else "silindi", "dolu" if dolu else "boş"))


def sunucu_diskleri(saglik=True):
    """Sunucunun fiziksel diskleri. `id`, listeden sonra değişen ya da yerine başkası gelen diski ele verir: yeniden başlatma ve içerik değişimi de bozar."""
    rc, out, err = kos("pvs", "--noheadings", "-o", "pv_name,vg_name")
    if rc:
        raise Hata("LVM bilgisi okunamadı: %s" % sebep(err))
    yerler = [(aygit(p[0]), p[1]) for p in map(str.split, out.splitlines()) if len(p) == 2 and p[0].startswith("/dev/")]
    yerler += [(aygit(p[0]), p[1]) for p in map(str.split, oku_dosya("/proc/mounts").splitlines()) if len(p) > 1 and p[0].startswith("/dev/")]
    yerler += acilista_baglanan() + zfs_aygitlari()
    dogrudan = []                                                                     # konuğa doğrudan verilmiş diskler; Proxmox bunları boş görür
    for klasor in ("qemu-server", "lxc"):
        for yol in glob.glob(KOK + "/etc/pve/%s/*.conf" % klasor):
            dogrudan += [(aygit(y), os.path.basename(yol)[:-5]) for s in oku_dosya(yol[len(KOK):]).splitlines() if not s.startswith("#") for y in re.findall(r"(/dev/[^,\s]+)", s)]
    acilis, r = oku_dosya("/proc/sys/kernel/random/boot_id").strip(), []
    for d in api("/nodes/%s/disks/list" % dugum(), *([] if saglik else ["--skipsmart", "1"])):
        yol = str(d.get("devpath", ""))
        if not DISK.fullmatch(yol):
            continue
        r.append({"path": yol, "id": hashlib.sha256("|".join([acilis, yol, *(str(d.get(k) or "") for k in ("serial", "wwn", "model", "size", "used"))]).encode()).hexdigest()[:16],
                  "model": temiz(d.get("model") or "").strip(), "serial": temiz(d.get("serial") or "").strip(), "kind": temiz(d.get("type") or ""), "size": tam(d.get("size")) // GB, "bytes": tam(d.get("size")), "health": temiz(d.get("health") or ""),
                  "used": temiz(d.get("used") or ""), "where": sorted({temiz(y) for a, y in yerler if diskteki(yol, a)}), "guests": sorted({no for a, no in dogrudan if diskteki(yol, a)}, key=int), "busy": mesgul(yol)})
    return r


def diskler():
    try:
        return sunucu_diskleri()
    except Hata:                                                                      # alınamazsa None, okumanın gerisi sürer
        return None


def disk_bul(v):
    if guncelleme_suruyor():
        raise Hata("Sunucuda güncelleme sürüyor. Bitmesini bekleyin.")
    d = next((d for d in sunucu_diskleri(False) if d["path"] == v.get("disk")), None)
    if not d or d["id"] != v.get("kimlik"):
        raise Hata("Bu disk değişmiş ya da yerinde başka bir disk var. \"Sunucudan oku\" deyip listeye yeniden bakın.")
    if d["guests"]:
        raise Hata("%s diskini %s numaralı makine doğrudan kullanıyor." % (d["path"], ", ".join(d["guests"])))
    return d


def disk_hazirla(i):
    """`disk=/dev/sdb kimlik=… tur=ext4|lvmthin|zfs ad=disk1`: boş diski biçimler, depo olarak ekler; zfs'te `disk2= kimlik2=` ikinci diski ayna yapar. Boş mu diye Proxmox da yeniden bakar."""
    v = secenek(i, "disk", "kimlik", "tur", "ad", "disk2", "kimlik2")
    d, tur, ad = disk_bul(v), v.get("tur"), v.get("ad", "")
    ikili = [d] + ([disk_bul({"disk": v.get("disk2"), "kimlik": v.get("kimlik2")})] if {"disk2", "kimlik2"} & set(v) else [])
    if tur not in DISK_TUR:
        raise Hata("Tür ext4, lvmthin ya da zfs olmalı.")
    for x in ikili:
        if x["used"] or x["busy"]:
            raise Hata("%s boş değil (%s). Önce sıfırlayın." % (x["path"], x["used"] or "kullanılıyor"))
    if len(ikili) == 2:
        if tur != "zfs":
            raise Hata("İkinci disk yalnız ZFS aynasında kullanılır.")
        if d["path"] == ikili[1]["path"] or (d["serial"] and d["serial"] == ikili[1]["serial"]):
            raise Hata("Ayna için iki ayrı disk gerekir.")
        if abs(d["bytes"] - ikili[1]["bytes"]) > ZFS_PAY:
            raise Hata("Ayna için iki disk aynı boyutta olmalı: %s ve %s farklı." % (d["path"], ikili[1]["path"]))
    yeni_depo_adi(ad)
    if re.match(r"mirror|raidz|draid|spare|log$|snapshot|pvmove", ad) or re.search(r"_(?:[tcv]data|[tcr]meta|[cv]orig|mlog|[mr]image|pmspare)", ad):      # LVM ve ZFS yarı yolda reddeder
        raise Hata("%s adını LVM ya da ZFS kendisi kullanır; başka ad yazın." % ad)
    if tur == "lvmthin" and d["size"] < 5:
        raise Hata("LVM-thin için en az 5 GB'lık disk gerekir.")
    if tur == "ext4" and os.path.isdir(KOK + "/mnt/pve/" + ad) and os.listdir(KOK + "/mnt/pve/" + ad):
        raise Hata("/mnt/pve/%s klasörü boş değil; başka ad yazın." % ad)
    uc, secim, *ek = DISK_TUR[tur]
    ek += ["mirror" if len(ikili) == 2 else "single"] if tur == "zfs" else []
    yollar = [x["path"] for x in ikili]
    rc, out, err = kos("pvesh", "create", "/nodes/%s/disks/%s" % (dugum(), uc), "--name", ad, secim, ",".join(yollar), *ek, "--add_storage", "1", sure=3600)
    if ad in depolar():
        print("Disk hazır: %s, %s deposu oldu (%s, %d GB)." % (" ve ".join(yollar), ad, "ZFS aynası" if len(ikili) == 2 else tur, d["size"]))
        return
    neden = (re.findall(r"^TASK ERROR: (.+)$", out + "\n" + err, re.M) or [sebep(err if err.strip() else out)])[-1][:300]
    if tam(depo_ayarlari().get(ad, {}).get("disable")):                               # Proxmox adı önceden kapalı olarak ayırır, hatada geri almaz
        kos("pvesm", "remove", ad)
    bos = [x["path"] for x in sunucu_diskleri(False) if not x["used"] and not x["busy"]]
    dolu = [y for y in yollar if y not in bos]
    if not dolu:
        raise Hata("%s: %s" % (", ".join(yollar), neden))
    raise Yarim("%s hazırlanamadı: %s. Disk artık boş değil (%s); listeden sıfırlayıp yeniden deneyin." % (", ".join(yollar), neden.rstrip("."), ", ".join(dolu)))


def disk_degistir(i):
    """`havuz=ayna eski=<numara> disk=/dev/sdd kimlik=…`: havuzun sorunlu diskinin yerine boş diski koyar. `zpool replace -f` kullanılmaz: dolu diski ZFS de reddeder."""
    v = secenek(i, "havuz", "eski", "disk", "kimlik")
    d = disk_bul(v)
    havuzlar = zfs_havuzlari(sunucu_diskleri(False))
    if havuzlar is None:
        raise Hata("ZFS havuzlarının durumu okunamadı.")
    h = next((h for h in havuzlar if h["name"] == v.get("havuz")), None)
    eski = next((b for b in h["bad"] if b["guid"] and b["guid"] == v.get("eski")), None) if h else None
    if not eski:
        raise Hata("Bu havuzda böyle sorunlu bir disk artık yok. \"Sunucudan oku\" deyip yeniden bakın.")
    if h["root"]:
        raise Hata("%s sunucunun açılış havuzu. Yeni diske açılış bölümü de kurmak gerekir; Proxmox belgesindeki \"Changing a failed bootable device\" adımlarını izleyin." % h["name"])
    if h["resilver"] >= 0:
        raise Hata("%s havuzunun diskleri eşitleniyor. Bitmesini bekleyin." % h["name"])
    if h["state"] not in ("ONLINE", "DEGRADED"):
        raise Hata("%s havuzuna ulaşılamıyor (%s); disk bu durumda değiştirilemez." % (h["name"], h["state"]))
    if d["used"] or d["busy"] or d["where"]:
        raise Hata("%s boş değil (%s). Önce sıfırlayın." % (d["path"], d["used"] or ", ".join(d["where"]) or "kullanılıyor"))
    if d["bytes"] < h["need"] - ZFS_PAY:
        raise Hata("%s küçük: yeni disk havuzdaki disklerden küçük olamaz." % d["path"])
    kalici = [y[len(KOK):] for y in sorted(glob.glob(KOK + "/dev/disk/by-id/*")) if aygit(y[len(KOK):]) == d["path"]]      # sdb gibi adlar yeniden başlatınca değişebilir
    rc, out, err = kos("zpool", "replace", h["name"], eski["guid"], (kalici or [d["path"]])[0], sure=600)
    if any(p == h["name"] and diskteki(d["path"], a) for a, p in zfs_aygitlari()):
        print("%s, %s havuzuna eklendi; eşitleme başladı. Bitene kadar havuzun disklerini çıkarmayın." % (d["path"], h["name"]))
        return
    neden = sebep(err if err.strip() else out).rstrip(".")
    son = next((x for x in sunucu_diskleri(False) if x["path"] == d["path"]), None)
    if son and not son["used"] and not son["busy"]:
        raise Hata("Disk değiştirilemedi, havuz olduğu gibi duruyor: %s" % neden)
    raise Yarim("Disk değiştirilemedi, havuz olduğu gibi duruyor: %s. %s artık boş değil; yeniden denemeden önce sıfırlayın." % (neden, d["path"]))


def disk_sifirla(i):
    """`disk=/dev/sdb kimlik=…`: bölüm tablosunu ve imzaları siler. Kullanılan diske dokunmaz."""
    d = disk_bul(secenek(i, "disk", "kimlik"))
    if not d["used"]:
        raise Hata("%s zaten boş." % d["path"])
    esi = sorted(a for a, c in depo_ayarlari().items() if any(y in (c.get("vgname"), str(c.get("pool") or "").split("/")[0]) or (str(c.get("path") or "") + "/").startswith(y.rstrip("/") + "/") for y in d["where"]))
    if d["busy"] or esi:
        raise Hata("%s kullanılıyor (%s); silinmedi." % (d["path"], ", ".join([d["used"], *d["where"], *("%s deposu" % a for a in esi)])))
    rc, out, err = kos("pvesh", "set", "/nodes/%s/disks/wipedisk" % dugum(), "--disk", d["path"], sure=600)
    for _ in range(4):                                                                # çekirdek yeni bölüm tablosunu birkaç saniyede görür
        son = next((x for x in sunucu_diskleri(False) if x["path"] == d["path"]), None)
        if rc or (son and not son["used"]):
            break
        time.sleep(1)
    if rc or not son or son["used"]:
        raise Yarim("%s sıfırlanamadı: %s" % (d["path"], sebep(err if err.strip() else out)))
    print("Disk sıfırlandı: %s (%s, %d GB). Artık boş." % (d["path"], d["model"] or "model bilinmiyor", d["size"]))


def guncellemeler():
    """Proxmox'un bildiği bekleyen paketler; liste alınamazsa None. Listeyi Proxmox günde bir yeniler."""
    try:
        return [{"name": temiz(x.get("Package", "")), "from": temiz(x.get("OldVersion") or ""), "to": temiz(x.get("Version") or "")} for x in api("/nodes/%s/apt/update" % dugum())][:300]
    except (Hata, AttributeError, TypeError):
        return None


GUNCEL, KAYIT, SONUC = "keylab-guncelleme", "/var/log/keylab-guncelleme.log", "/var/lib/keylab-proxmox/guncelleme"   # systemd birimi, paket kaydı, "çıkış-kodu bitiş"
ACILACAK = "/var/lib/keylab-proxmox/acilacak.json"                                  # yeniden başlatmadan önce açık olan konuklar
EKRANLAR = {"vncproxy", "vncshell", "termproxy", "spiceproxy", "spiceshell"}         # açık konsol iş sayılmaz
# Ayrı systemd biriminde koşar: bağlantı kopsa da sürer. Değiştirilmiş ayar dosyası korunur, yenisi yanına .dpkg-dist diye yazılır.
KUR_PAKET = r"""umask 077
e="-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"
{ dpkg --force-confdef --force-confold --configure -a && apt-get -y -q -o DPkg::Lock::Timeout=300 $e dist-upgrade; } >"$1" 2>&1 </dev/null
rc=$?
echo "$rc $(date +%s)" >"$2.yeni" && mv "$2.yeni" "$2"
exit $rc"""


def guncelleme_suruyor():
    return kos("systemctl", "is-active", "--quiet", GUNCEL)[0] == 0


def guncelleme_durumu():
    """KeyLab'dan başlatılan son güncelleme; hiç yoksa None."""
    f, surer = oku_dosya(SONUC).split(), guncelleme_suruyor()
    if not surer and len(f) != 2:
        return None
    kayit, tamam = oku_dosya(KAYIT), not surer and f[0] == "0"
    return {"running": surer, "ok": tamam, "end": 0 if surer else tam(f[1]), "kept": korunanlar(kayit), "log": [] if tamam or surer else [temiz(s) for s in kayit.splitlines()[-15:]]}


def korunanlar(kayit):
    return sorted({temiz(y) for y in re.findall(r"^Configuration file '(/[^']+)'", kayit, re.M)})[:50]


def deneme_kur():
    """Kurmadan dener → (kurulacak, kaldırılacak) paket adları."""
    rc, out, err = kos("apt-get", "-s", "-q", "dist-upgrade", sure=180)
    if rc:
        raise Hata("Paketler hesaplanamadı: %s" % sebep(err))
    return [re.findall(r"^%s (\S+)" % k, out, re.M) for k in ("Inst", "(?:Remv|Purg)")]


def kaldirilacaklar():
    try:
        return [temiz(p) for p in deneme_kur()[1]][:100]
    except Hata:
        return None


def yeni_cekirdek():
    """Kurulu ama çalışmayan yeni çekirdek; yoksa ya da elle bir çekirdek sabitlenmişse boş."""
    sira = lambda s: [int(x) for x in re.findall(r"\d+", s)]  # noqa: E731
    calisan = oku_dosya("/proc/sys/kernel/osrelease").strip()
    kurulu = [os.path.basename(y)[len("vmlinuz-"):] for y in glob.glob(KOK + "/boot/vmlinuz-*-pve")]
    en = max(kurulu, key=sira, default="")
    return temiz(en) if calisan and en and sira(en) > sira(calisan) and not os.path.exists(KOK + "/etc/kernel/proxmox-boot-pin") else ""


def bosta_mi():
    """Sunucuyu ilgilendiren işten önce: yedek, kopyalama, güncelleme gibi süren iş varsa durur."""
    if guncelleme_suruyor():
        raise Hata("Sunucuda güncelleme sürüyor. Bitmesini bekleyin.")
    surenler = [g for g in api("/nodes/%s/tasks" % dugum(), "--source", "active") if not gorev_durumu(g) and not g.get("endtime") and g.get("type") not in EKRANLAR]
    if surenler:
        raise Hata("Proxmox'ta süren iş var: %s. Bitince yeniden deneyin." % ", ".join(temiz("%s %s" % (g.get("type", ""), g.get("id") or "")).strip() for g in surenler[:5]))


def sunucu_guncelle(i):
    """`kaldir=yok` ya da `kaldir=a,b`: kullanıcının gördüğü kaldırılacak paketler; fazlası çıkarsa kurmaz."""
    onay = secenek(i, "kaldir").get("kaldir", "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9+.:,-]*", onay):
        raise Hata("Kaldırılacak paketler anlaşılamadı.")
    bosta_mi()
    rc, _, err = kos("apt-get", "update", "-q", "-o", "APT::Update::Error-Mode=any", "-o", "DPkg::Lock::Timeout=120", sure=900)
    if rc:
        neden = next((s[3:] for s in err.splitlines() if s.startswith("E: ")), sebep(err))[:300]
        raise Hata("Paket listesi yenilenemedi, hiçbir şey kurulmadı: %s%s" % (neden, " Aboneliğiniz yoksa Proxmox'un Repositories sayfasında enterprise deposunu kapatıp No-Subscription deposunu açın." if "enterprise.proxmox.com" in err else ""))
    kur_, kaldir = deneme_kur()
    fazla = sorted(set(kaldir) - set(onay.split(",")))
    if "proxmox-ve" in kaldir:
        raise Hata("Bu güncelleme Proxmox'un kendisini (proxmox-ve) kaldırırdı; hiçbir şey kurulmadı. Paket depolarını denetleyin.")
    if fazla:
        raise Hata("Bu güncelleme şu paketleri kaldırır: %s. Hiçbir şey kurulmadı; \"Sunucudan oku\" deyip listeyi görün, sonra yeniden deneyin." % ", ".join(fazla[:20]))
    if not kur_ and not kaldir:
        print("Sunucu güncel; kurulacak paket yok.")
        return
    os.makedirs(KOK + os.path.dirname(SONUC), mode=0o700, exist_ok=True)
    if os.path.exists(KOK + SONUC):
        os.unlink(KOK + SONUC)
    print("%d paket kuruluyor." % len(kur_))
    rc, _, err = kos("systemd-run", "--quiet", "--wait", "--collect", "--unit=" + GUNCEL, "--setenv=DEBIAN_FRONTEND=noninteractive", "--setenv=APT_LISTCHANGES_FRONTEND=none", "--setenv=UCF_FORCE_CONFFOLD=1", "--setenv=LC_ALL=C",
                     "--setenv=PATH=" + os.environ.get("PATH", ""), "/bin/sh", "-c", KUR_PAKET, "sh", KOK + KAYIT, KOK + SONUC, sure=UZUN)
    if not os.path.exists(KOK + SONUC):
        raise Hata("Güncelleme başlatılamadı ya da sonucu okunamadı: %s" % sebep(err))
    kayit = oku_dosya(KAYIT)
    if rc:
        neden = [s for s in kayit.splitlines() if s.startswith(("E: ", "dpkg: error"))]
        raise Yarim("güncelleme tamamlanamadı: %s. Ayrıntı sunucuda: %s. Yeniden \"Güncelle\" demek kaldığı yerden sürdürür." % ((neden or [sebep(kayit)])[0][:300].rstrip("."), KAYIT))
    print("Güncelleme bitti.")
    if korunanlar(kayit):
        print("Değiştirdiğiniz ayar dosyaları korundu: %s. Paketle gelen yenileri yanlarında .dpkg-dist adıyla duruyor." % ", ".join(korunanlar(kayit)))
    if yeni_cekirdek():
        print("Yeni çekirdek (%s) sunucu yeniden başlayınca devreye girer." % yeni_cekirdek())


def acilacaklar(saat=24):
    """Yeniden başlatmadan önce açık olup şimdi kapalı duran konuklar: [(tür, numara, ad)]. Eski kayıt sayılmaz."""
    try:
        k = json.loads(oku_dosya(ACILACAK))
        eski = {tuple(x) for x in k["konuk"]} if time.time() - k["zaman"] < saat * 3600 else set()
    except (ValueError, KeyError, TypeError):
        return []
    return [(t, n, str(m.get("name") or "")) for t, n, m in konuklar() if (t, n, str(m.get("name") or "")) in eski and m.get("status") != "running"]


def liste_yaz(l):
    return ", ".join("%s (%s)" % (temiz(ad), no) for _, no, ad in l)


def konuklari_ac(l):
    """Verilen konukları Proxmox'un açılış sırasıyla açar → açılmayanlar."""
    if not l:
        return []
    kos("pvesh", "create", "/nodes/%s/startall" % dugum(), "--force", "1", "--vms", ",".join(no for _, no, _ in l), sure=3600)
    son = time.time() + float(os.environ.get("MOTOR_BEKLE", "180"))
    while True:
        acik = {(t, n) for t, n, m in konuklar() if m.get("status") == "running"}
        kalan = [k for k in l if k[:2] not in acik]
        if not kalan or time.time() >= son:
            return kalan
        time.sleep(3)


def sunucu_kapat(i):
    """Yeniden başlatmadan önce: açık konukları yazar ve düzgünce kapatır. Biri kapanmazsa kapananları geri açar, sunucu yeniden başlatılmaz."""
    if os.path.exists(KOK + "/etc/pve/corosync.conf"):
        raise Hata("Bu Proxmox bir kümenin parçası; yeniden başlatmayı Proxmox ekranından yapın.")
    bosta_mi()
    if kos("dpkg", "--audit")[1].strip():
        raise Hata("Yarım kalmış paket kurulumu var; sunucu böyle yeniden başlatılmaz. Önce \"Güncelle\" deyin.")
    acik = []
    for tur, no, m in konuklar():
        if m.get("status") != "running":
            continue
        ad = str(m.get("name") or "")
        if tur == "vm" and bizim(tur, m) and ayar_isosu(ayar(tur, no), no) and not yanit(no):
            raise Hata("%s (%s) kuruluyor; bitmesini bekleyin." % (temiz(ad), no))
        acik.append((tur, no, ad))
    os.makedirs(KOK + os.path.dirname(ACILACAK), mode=0o700, exist_ok=True)
    with open(KOK + ACILACAK, "w", encoding="utf-8") as f:
        json.dump({"zaman": int(time.time()), "konuk": acik}, f)
    if not acik:
        print("Açık konuk yok.")
        return
    _, _, err = kos("pvesh", "create", "/nodes/%s/stopall" % dugum(), "--force-stop", "0", "--timeout", "180", sure=3600)
    kapanan = acilacaklar()
    kalan = [k for k in acik if k not in kapanan]
    if kalan:
        acilmayan = konuklari_ac(kapanan)
        os.unlink(KOK + ACILACAK)
        raise Hata("%s kapanmadı; sunucu yeniden başlatılmadı%s%s Kapanmayanı \"Zorla durdur\" ile kapatıp yeniden deneyebilirsiniz; kaydedilmemiş veri kaybolabilir." % (
            liste_yaz(kalan), ", kapananlar yeniden açıldı." if kapanan and not acilmayan else ".", " Yeniden açılmayan: %s." % liste_yaz(acilmayan) if acilmayan else ""))
    print("Kapatıldı: %s." % liste_yaz(acik))


def sunucu_ac(i):
    """Önceden açık olanları açar. Proxmox'un kendi açılışı (pve-guests) bitmeden karışmaz."""
    son = time.time() + float(os.environ.get("MOTOR_BEKLE", "600"))
    while kos("systemctl", "is-active", "pve-guests")[1].strip() not in ("active", "failed") and time.time() < son:
        time.sleep(3)
    l = acilacaklar()
    kalan = konuklari_ac(l)
    if os.path.exists(KOK + ACILACAK):
        os.unlink(KOK + ACILACAK)
    if kalan:
        raise Yarim("açılmayan: %s. Diğerleri açık." % liste_yaz(kalan))
    print("Açıldı: %s." % liste_yaz(l) if l else "Önceden açık olanların hepsi zaten açık.")


# kopyanın içinde koşar: aynı makine kimliğiyle DHCP aynı adresi verebilir, aynı SSH anahtarı iki sunucuyu ayırt edilemez yapar.
# $1 yeni ad, gerisi eski=yeni MAC: Ubuntu kurucusu ağ ayarını MAC'e bağlar, kopyanın MAC'i başka olduğu için ağa çıkamazdı
KIMLIK = r"""set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
rm -f /etc/ssh/ssh_host_*_key /etc/ssh/ssh_host_*_key.pub
ssh-keygen -A >/dev/null
: > /etc/machine-id
[ -L /var/lib/dbus/machine-id ] || rm -f /var/lib/dbus/machine-id
eski=$(cat /etc/hostname)
echo "$1" > /etc/hostname
if [ -n "$eski" ]; then
  yeni=$(sed "s/\b$eski\b/$1/g" /etc/hosts)
  printf '%s\n' "$yeni" > /etc/hosts
fi
shift
for cift in "$@"; do
  grep -rliF -- "${cift%=*}" /etc/netplan /etc/cloud/cloud.cfg.d /etc/systemd/network /etc/network /etc/NetworkManager/system-connections /etc/udev/rules.d 2>/dev/null |
    while IFS= read -r dosya; do sed -i "s/${cift%=*}/${cift#*=}/Ig" "$dosya"; done
done
sync
"""


def mac_ciftleri(eski, yeni):
    """Aslının ve kopyanın ayarından `eski=yeni` MAC listesi."""
    def mac(c, k):
        m = re.search(r"(?:^|[=,])((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})(?:,|$)", str(c.get(k, "")))
        return m.group(1).lower() if m else ""
    return ["%s=%s" % (mac(eski, k), mac(yeni, k)) for k in sorted(yeni) if re.fullmatch(r"net[0-9]+", k) and mac(eski, k) and mac(yeni, k) and mac(eski, k) != mac(yeni, k)]


def kimlik_yenile(tur, no, ad, macler):
    """Kopyayı ağa bağlamadan açar, kimliğini yeniler, kapatır."""
    komut, c = KOMUT[tur][1], api_ayar(tur, no)
    aglar = {k: str(d) for k, d in c.items() if tur == "vm" and re.fullmatch(r"net[0-9]+", k)}         # container'ın makine kimliğini Proxmox kopyalarken yeniler

    def yap(hata, *a, sure=300):
        rc, out, err = kos(*a, sure=sure)
        if rc:
            raise Hata("%s: %s" % (hata, sebep(err)))
        return out

    def bagla(acik):
        for k, d in aglar.items():
            yap("ağ ayarı değişmedi", komut, "set", no, "--" + k, d if acik else ",".join([x for x in d.split(",") if not x.startswith("link_down=")] + ["link_down=1"]))
    bagla(False)
    try:
        yap("açılamadı", komut, "start", no)
        if tur == "ct":
            yap("kimlik yenilenemedi", "pct", "exec", no, "--", "/bin/sh", "-c", KIMLIK, "sh", ad, *macler)
        else:
            son = time.monotonic() + int(os.environ.get("MOTOR_BEKLE", "300"))
            while not yanit(no):
                if time.monotonic() > son:
                    raise Hata("yanıt vermedi")
                time.sleep(min(5, max(0.01, son - time.monotonic())))
            j = json.loads(yap("kimlik yenilenemedi", "qm", "guest", "exec", no, "--timeout", "60", "--", "/bin/sh", "-c", KIMLIK, "sh", ad, *macler) or "{}")
            if j.get("exitcode") != 0:
                raise Hata("kimlik yenilenemedi: %s" % temiz(sebep(str(j.get("err-data") or ""))))
        yap("kapatılamadı", komut, "shutdown", no, "--timeout", "120")
    except ValueError:
        raise Hata("kimlik yenilenemedi")
    finally:
        kos(komut, "stop", no, sure=120)                                            # kapalıysa bir şey yapmaz; ağ ancak bundan sonra geri bağlanır
        bagla(True)


def kopyala(i):
    tur, no, m = konuk(i)
    c, ad, depo, kim = api_ayar(tur, no), secenek(i, "ad").get("ad", ""), str(i.get("depo", "")), "%s (%s)" % (m.get("name"), no)
    if not AD.fullmatch(ad):
        raise Hata("Ad küçük harf, rakam ve tireden oluşmalı.")
    if any(str(x.get("name")) == ad for _, _, x in konuklar()):
        raise Hata("%s adında bir konuk zaten var." % ad)
    hazir_mi(tur, no, m, c)
    if m.get("status") != "stopped":                                                # açıkken alınan kopya yarım yazılmış veri taşıyabilir
        raise Hata("%s açık. Önce kapatın." % kim)
    if {"vm": "images", "ct": "rootdir"}[tur] not in depolar().get(depo, ([],))[0]:
        raise Hata("Depo etkin değil ya da %s diski tutmuyor: %s" % (tur.upper(), temiz(depo)))
    yeni, komut = str(api("/cluster/nextid")), KOMUT[tur][1]
    rc, _, err = kos(komut, "clone", no, yeni, "--name" if tur == "vm" else "--hostname", ad, "--full", "1", "--storage", depo, sure=UZUN)
    if rc:
        raise Hata("%s kopyalanamadı: %s" % (kim, sebep(err)))
    print("%s kopyalandı: %s (%s)." % (kim, ad, yeni))
    yc = api_ayar(tur, yeni)
    for k, d in yc.items() if tur == "ct" else ():
        if re.fullmatch(r"net[0-9]+", k) and net_ayir(d).get("ip", "dhcp") not in ("dhcp", "manual", "auto"):
            rc, _, err = kos("pct", "set", yeni, "--" + k, ",".join([x for x in str(d).split(",") if not x.startswith(("ip=", "gw="))] + ["ip=dhcp"]))
            if rc:
                raise Hata("Kopyanın adresi değiştirilemedi: %s. Aslıyla aynı anda çalıştırmayın." % sebep(err))
            print("Aslı sabit IP'li; çakışmasın diye kopya adresini DHCP'den alacak.")
    if not bizim(tur, m):
        print("UYARI: KeyLab'ın kurmadığı bir konuk. SSH sunucu anahtarı ve içinde yazılı ayarlar aslıyla aynı; ağ ayarı eski MAC adresine bağlıysa ağa çıkamaz. İkisini aynı anda çalıştırmadan önce değiştirin.")
        return
    kopya_kimligi(tur, yeni, ad, mac_ciftleri(c, yc))


def kopya_kimligi(tur, no, ad, macler):
    try:
        kimlik_yenile(tur, no, ad, macler)
    except Hata as e:
        raise Yarim("%s (%s) açıldı ama kimliği yenilenemedi: %s. Aslıyla aynı anda çalıştırmayın ya da silip yeniden deneyin." % (ad, no, e))
    print("Kopyanın makine kimliği, SSH sunucu anahtarı, ağ ayarındaki MAC adresi ve adı yenilendi. Kapalı durumda; başlatmak size kalmış.")


def snapshotlar(tur, no):
    """→ [{name, time, ram, ready}], yeniden eskiye. Ayar dosyasından okunur: pvesh konuk başına ayrı çağrı isterdi."""
    r, s = [], None
    for satir in ayar_dosyasi(tur, no).splitlines():
        m, (k, _, deger) = re.fullmatch(r"\[(.+)\]\s*", satir), satir.partition(":")
        if m:
            s = {"name": m.group(1), "time": 0, "ram": False, "ready": True} if snap_adi(m.group(1)) else None
            r += [s] if s else []
        elif s and k == "snaptime":
            s["time"] = tam(deger)
        elif s and k == "vmstate":
            s["ram"] = True
        elif s and k == "snapstate":                                                # yarım kalmış alma ya da silme
            s["ready"] = False
    return sorted(r, key=lambda x: -x["time"])


def snap_adi(ad):
    return bool(SNAP.fullmatch(ad)) and ad.lower() not in SNAP_OZEL


def snapshot(i):
    """al | don | snapsil; VM ve CT'de aynı yol."""
    tur, no, m = konuk(i)
    is_, ad, kim, acik = i["is"], str(i.get("snapshot", "")), "%s (%s)" % (m.get("name"), no), m.get("status") == "running"
    if not snap_adi(ad):
        raise Hata("Snapshot adı harfle başlamalı; 2-40 karakter, yalnız harf, rakam, - ve _ (current, pending, vzdump olamaz).")
    var = next((s for s in snapshotlar(tur, no) if s["name"] == ad), None)
    if is_ == "al":
        if var:
            raise Hata("%s: %s adında bir snapshot zaten var." % (kim, ad))
        if bizim(tur, m) and ayar_isosu(ayar(tur, no), no):                              # ISO sonra silinir: bu snapshot'a dönen VM açılmazdı
            raise Hata("%s: önce kurulumu tamamlayın." % kim)
        komut, metin = ["snapshot", no, ad], "snapshot alındı: %s. Bellek kaydedilmedi, yalnız diskler ve ayarlar." % ad
    elif not var:
        raise Hata("%s: %s adında bir snapshot yok. Listeyi yeniden okuyun." % (kim, ad))
    elif is_ == "don":
        if not var["ready"]:
            raise Hata("%s: %s yarım kalmış bir snapshot, geri dönülemez." % (kim, ad))
        komut, metin = ["rollback", no, ad] + (["--start", "1"] if acik else []), "%s snapshot'ına dönüldü." % ad
    else:
        komut, metin = ["delsnapshot", no, ad], "%s snapshot'ı silindi; konuğun şimdiki hâli değişmedi." % ad
    rc, _, err = kos(KOMUT[tur][1], *komut, sure=3600)
    if rc:
        ipucu = next((t for k, t in (("feature is not available", " Diskin bulunduğu depo snapshot desteklemiyor."), ("most recent snapshot", " Bu depoda yalnız en yeni snapshot'a dönülür; önce daha yenilerini silin.")) if k in err), "")
        raise Hata("%s: %s%s" % (kim, sebep(err), ipucu))
    print("%s: %s" % (kim, metin))


def yedekler(depo):
    """→ [{vol, kind, guest, time, size (MB), note, protected}], yeniden eskiye"""
    r = []
    for ad in depo:
        for y in api("/nodes/%s/storage/%s/content" % (dugum(), ad), "--content", "backup"):
            m = YEDEK.fullmatch(str(y.get("volid", "")))
            if m:
                r.append({"vol": m.group(0), "kind": "vm" if (m.group(1) or m.group(3)) in ("qemu", "vm") else "ct", "guest": m.group(2) or m.group(4), "time": tam(y.get("ctime")),
                          "size": tam(y.get("size")) // 1024 ** 2, "note": temiz(str(y.get("notes") or "").split("\n")[0])[:100], "protected": bool(tam(y.get("protected")))})
    return sorted(r, key=lambda y: -y["time"])


def yedek_al(i):
    tur, no, m = konuk(i)
    depo, kim = str(i.get("depo", "")), "%s (%s)" % (m.get("name"), no)
    if "backup" not in depolar().get(depo, ([],))[0]:
        raise Hata("Depo etkin değil ya da yedek tutmuyor: %s" % temiz(depo))
    if bizim(tur, m) and ayar_isosu(ayar(tur, no), no):                                  # yedek, sonra silinecek ayar ISO'suna bağlı kalırdı
        raise Hata("%s: önce kurulumu tamamlayın." % kim)
    # --remove 0: deponun saklama kuralı eski yedekleri bu sırada silmesin
    rc, out, err = kos("vzdump", no, "--storage", depo, "--mode", "snapshot", "--compress", "zstd", "--remove", "0", "--notes-template", "{{guestname}}", sure=UZUN)
    if rc:
        neden = re.search(r"ERROR: Backup (?:of VM \d+|job) failed - (.+)", err + "\n" + out)
        raise Hata("%s: %s" % (kim, temiz(neden.group(1)) if neden else sebep(err)))
    print("%s: yedek alındı (%s)." % (kim, depo))


def zamanlar():
    """Zamanlanmış yedekler; yalnız KeyLab'ın açtıkları (keylab-…) KeyLab'dan silinir."""
    r = []
    for j in api("/cluster/backup"):
        sakla = j.get("prune-backups") or {}
        sakla = sakla if isinstance(sakla, dict) else dict(x.split("=", 1) for x in str(sakla).split(",") if "=" in x)
        r.append({"id": temiz(j.get("id", "")), "on": bool(tam(j.get("enabled", 1))), "when": temiz(j.get("schedule") or ("%s %s" % (j.get("dow") or "", j.get("starttime") or "")).strip()), "store": temiz(j.get("storage") or ""),
                  "guests": [] if tam(j.get("all")) else [x for x in str(j.get("vmid") or "").split(",") if x.isdigit()], "all": bool(tam(j.get("all"))), "keep": tam(sakla.get("keep-last")), "next": tam(j.get("next-run"))})
    return r


def zaman_ekle(i):
    """`gun=her|mon,wed saat=03:00 sakla=7 konuk=hepsi|101,102`; depo ayrı değişkende."""
    v, depo = dict(p.partition("=")[::2] for p in str(i.get("zaman", "")).split()), str(i.get("depo", ""))
    gunler, saat = v.get("gun", "").split(","), v.get("saat", "")
    if set(v) != {"gun", "saat", "sakla", "konuk"} or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", saat) or not re.fullmatch(r"[1-9][0-9]{0,2}", v["sakla"]):
        raise Hata("Yedek zamanı anlaşılamadı.")
    if gunler != ["her"] and (len(set(gunler)) != len(gunler) or not set(gunler) <= {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}):
        raise Hata("Yedek günü anlaşılamadı.")
    if "backup" not in depolar().get(depo, ([],))[0]:
        raise Hata("Depo etkin değil ya da yedek tutmuyor: %s" % temiz(depo))
    secilen = v["konuk"].split(",")
    yok = [n for n in secilen if n not in {n for _, n, _ in konuklar()}] if secilen != ["hepsi"] else []
    if yok or len(set(secilen)) != len(secilen):
        raise Hata("Konuk bulunamadı: %s. Listeyi yeniden okuyun." % temiz(", ".join(yok))[:80])
    var, n = {z["id"] for z in zamanlar()}, 1
    while "keylab-%d" % n in var:
        n += 1
    ne_zaman = saat if gunler == ["her"] else "%s %s" % (",".join(gunler), saat)
    rc, _, err = kos("pvesh", "create", "/cluster/backup", "--id", "keylab-%d" % n, "--schedule", ne_zaman, "--storage", depo, "--mode", "snapshot", "--compress", "zstd", "--prune-backups", "keep-last=%s" % v["sakla"],
                     "--enabled", "1", "--repeat-missed", "1", "--notes-template", "{{guestname}}", *(["--all", "1"] if secilen == ["hepsi"] else ["--vmid", ",".join(secilen)]))
    if rc:
        raise Hata(sebep(err))
    print("Zamanlandı: %s, depo %s, her birinden son %s yedek saklanır." % (ne_zaman, depo, v["sakla"]))


def zaman_ac(i):
    """`ayar`: acik=1|0. Duraklatılan zamanlama silinmez; sürdürülünce sıradaki saatini bekler."""
    ad, v = str(i.get("zaman", "")), secenek(i, "acik").get("acik", "")
    if v not in ("0", "1"):
        raise Hata("İstek anlaşılamadı.")
    if not re.fullmatch(r"keylab-[1-9][0-9]{0,3}", ad) or ad not in {z["id"] for z in zamanlar()}:
        raise Hata("Bu zamanlama bulunamadı ya da KeyLab'dan açılmadı. Listeyi yeniden okuyun.")
    rc, _, err = kos("pvesh", "set", "/cluster/backup/" + ad, "--enabled", v)
    if rc:
        raise Hata(sebep(err))
    print("Zamanlanmış yedek %s." % ("sürüyor" if v == "1" else "duraklatıldı"))


def zaman_sil(i):
    ad = str(i.get("zaman", ""))
    if not re.fullmatch(r"keylab-[1-9][0-9]{0,3}", ad) or ad not in {z["id"] for z in zamanlar()}:
        raise Hata("Bu zamanlama bulunamadı ya da KeyLab'dan açılmadı. Listeyi yeniden okuyun.")
    rc, _, err = kos("pvesh", "delete", "/cluster/backup/" + ad)
    if rc:
        raise Hata(sebep(err))
    print("Zamanlama silindi; alınmış yedekler duruyor.")


def yedek_bul(i):
    vol = str(i.get("yedek", ""))
    y = next((y for y in yedekler([ad for ad, (tur, _, _) in depolar().items() if "backup" in tur and vol.startswith(ad + ":")]) if y["vol"] == vol), None) if YEDEK.fullmatch(vol) else None
    if not y:
        raise Hata("Bu yedek bulunamadı. Listeyi yeniden okuyun.")
    return y


def geri_yukle(y, no, *a):
    rc, _, err = kos(*(["qmrestore", y["vol"], no] if y["kind"] == "vm" else ["pct", "restore", no, y["vol"]]), *a, sure=UZUN)
    if "allow-identity-mismatch" in err:                                            # Proxmox 9.2+: numara aynı, makine başka
        raise Hata("Bu yedek %s numarasını daha önce kullanan başka bir makinenin; üstüne yazılmadı. Yedeği ayrı olarak geri yükleyin." % no)
    if rc:
        raise Hata("%s: %s" % (no, sebep(err)))


def yedek_ac(i):
    """Yedeği ayrı konuk olarak açar. Eski numarası boşsa o numarayla ve aynı ağ adresiyle, doluysa yeni numara ve yeni ağ adresiyle."""
    y, depo = yedek_bul(i), str(i.get("depo", ""))
    tur, no = y["kind"], y["guest"]
    if {"vm": "images", "ct": "rootdir"}[tur] not in depolar().get(depo, ([],))[0]:
        raise Hata("Depo etkin değil ya da %s diski tutmuyor: %s" % (tur.upper(), temiz(depo)))
    dolu = kos("pvesh", "get", "/cluster/nextid", "--vmid", no)[0] != 0
    if dolu:
        no = str(api("/cluster/nextid"))
    geri_yukle(y, no, "--storage", depo, *(["--unique", "1"] if dolu else []))
    hepsi = konuklar()
    ad = next((str(m.get("name") or "") for t, n, m in hepsi if (t, n) == (tur, no)), "")
    if dolu and AD.fullmatch(ad) and any(m.get("name") == ad for _, n, m in hepsi if n != no):   # aynı adlı iki konuk karışmasın
        ad = "%s-%s" % (ad[:30].rstrip("-"), no)
        rc, _, err = kos(KOMUT[tur][1], "set", no, {"vm": "--name", "ct": "--hostname"}[tur], ad)
        if rc:
            raise Hata("%s numarasıyla geri yüklendi ama adı değiştirilemedi: %s" % (no, sebep(err)))
    print("Yedek geri yüklendi: %s (%s). Kapalı durumda; başlatmak size kalmış." % (ad, no))
    if dolu and tur == "vm":                                                        # --unique MAC'i değiştirir; container'ın ağ ayarını Proxmox kendisi yazar
        c, (rc, eski, _) = api_ayar(tur, no), kos("pvesm", "extractconfig", y["vol"], sure=300)
        macler = mac_ciftleri(dict(x.split(": ", 1) for x in eski.split("\n[")[0].splitlines() if x.startswith("net") and ": " in x), c) if not rc else []
        m = next((m for t, n, m in hepsi if (t, n) == (tur, no)), {})
        if not macler or not bizim(tur, m) or ayar_isosu(c, y["guest"]) or ayar_isosu(c, no):
            print("UYARI: aslı durduğu için ağ adresi (MAC) yenilendi. İçindeki ağ ayarı eski MAC adresine bağlıysa ağa çıkamaz; konsoldan düzeltin.")
            return
        kopya_kimligi(tur, no, ad, macler)


def yedek_yaz(i):
    """Yedeği, alındığı konuğun üstüne yazar."""
    tur, no, m = konuk(i)
    y, kim, a = yedek_bul(i), "%s (%s)" % (m.get("name"), no), ["--force", "1"]
    if (y["kind"], y["guest"]) != (tur, no):
        raise Hata("Bu yedek %s konuğunun değil; hiçbir şey yapılmadı." % no)
    if m.get("status") != "stopped":
        raise Hata("%s açık. Önce kapatın." % kim)
    if tur == "ct":                                                                 # pct bütün diskleri siler ve depo verilmezse 'local' kullanır
        c = api("/nodes/%s/lxc/%s/config" % (dugum(), no))
        if any(re.fullmatch(r"mp[0-9]+", k) for k in c):
            raise Hata("%s: container'ın ek diski ya da bağlı klasörü var; üstüne yazmak onu da silebilir. Yedeği ayrı bir container olarak geri yükleyin." % kim)
        a += ["--storage", str(c.get("rootfs", "")).split(":")[0]]
    geri_yukle(y, no, *a)
    print("%s yedekteki hâline döndü. Kapalı durumda; başlatmak size kalmış." % kim)


def yedek_koru(i):
    """`ayar`: koru=1|0. Korunan yedeği ne zamanlanmış yedek ne de KeyLab siler."""
    y, v = yedek_bul(i), secenek(i, "koru").get("koru", "")
    if v not in ("0", "1"):
        raise Hata("İstek anlaşılamadı.")
    rc, _, err = kos("pvesh", "set", "/nodes/%s/storage/%s/content/%s" % (dugum(), y["vol"].split(":", 1)[0], y["vol"]), "--protected", v)
    if rc:
        raise Hata(sebep(err))
    print("Yedek %s: %s" % ("artık korumalı" if v == "1" else "artık korumalı değil", y["vol"]))


def yedek_sil(i):
    y = yedek_bul(i)
    if y["protected"]:
        raise Hata("Bu yedek Proxmox'ta korumalı; silinmedi.")
    rc, _, err = kos("pvesm", "free", y["vol"], sure=UZUN)
    if rc:
        raise Hata(sebep(err))
    print("Yedek silindi: %s" % y["vol"])


def ayar_sil(iso):
    yol = ayar_yolu(iso)
    if os.path.isfile(yol) and not os.path.islink(yol):
        os.unlink(yol)


def ayar(tur, no):
    """KeyLab'ın açtığı konuğun ayarı; etiketi olmayan reddedilir."""
    c = api("/nodes/%s/%s/%s/config" % (dugum(), KOMUT[tur][0], no))
    if not bizim(tur, c):
        raise Hata("%s KeyLab'dan açılmadı, dokunulmadı." % no)
    c["bilgi"] = dict(p.split("=", 1) for p in (aciklama_ayir(c.get("description"))[0] or str(c.get("description", ""))).split() if "=" in p)
    return c


def ayar_isosu(c, no):
    """ide3'te takılı kendi ayar ISO'muz (yoksa boş)."""
    m = re.match(r"([A-Za-z][A-Za-z0-9_.-]*:iso/keylab-ayar-%s\.iso)(,|$)" % no, str(c.get("ide3", "")))
    return m.group(1) if m else ""


def durum(no):
    rc, out, _ = kos("qm", "status", no)
    m = re.match(r"status: (\w+)", out)
    return m.group(1) if not rc and m else ""


def yanit(no):
    try:
        return kos("qm", "agent", no, "ping", sure=15)[0] == 0
    except Hata:
        return False


def icerde(tur, no, *a):
    """Konuğun içinde salt okunur, kısa komut; çıkış kodu 0 değilse None."""
    try:
        if tur == "ct":
            rc, out, _ = kos("pct", "exec", no, "--", *a, sure=40)
            return None if rc else out
        rc, out, _ = kos("qm", "guest", "exec", no, "--timeout", "20", "--", *a, sure=40)
        j = json.loads(out) if not rc else {}
    except (Hata, ValueError):
        return None
    return str(j.get("out-data", "")) if j.get("exitcode") == 0 else None


def lsblk(no):
    return icerde("vm", no, "lsblk", "-bPno", "NAME,TYPE,PKNAME,SIZE,MOUNTPOINT")


def bolumler(out):
    """lsblk çıktısı → VM'in içindeki bölümler: {bağlama noktası: GB}"""
    return None if out is None else {y: int(b) / GB for b, y in re.findall(r'SIZE="(\d+)" MOUNTPOINT="([^"]+)"', out)}


def kullanilmayan(out):
    """lsblk çıktısı → açılış diskinin hiçbir bölüme katılmamış alanı (GB)"""
    r = re.findall(r'^NAME="([^"]+)" TYPE="(disk|part)" PKNAME="([^"]*)" SIZE="(\d+)" MOUNTPOINT="([^"]*)"', out or "", re.M)
    disk = next((ust for _, _, ust, _, yol in r if yol == "/boot/efi"), "")
    return max(0, sum(int(b) for ad, tur, _, b, _ in r if tur == "disk" and ad == disk) - sum(int(b) for _, tur, ust, b, _ in r if tur == "part" and ust == disk)) // GB


def beklenen(bilgi):
    """kurulan VM'de görülmesi gereken bölümler: {bağlama noktası: GB ya da None (boyutuna bakılmaz)}"""
    if bilgi.get("duzen") == "tek":
        return {"/boot/efi": None, "/": None}
    return {"/boot/efi": 1, "/boot": 2, **{yol or "[SWAP]": tam(bilgi.get(ad)) or None for ad, yol in BOLUM}}


def kontrol(tur, no, bilgi, disk):
    """→ [{id, result, text}]; result: ok | problem | unreadable"""
    def satir(ad, out, kotu):
        return {"id": ad, "result": "unreadable" if out is None else "problem" if kotu else "ok", "text": temiz(" ".join(kotu or [])).strip()}
    var = bolumler(disk)
    r = [] if tur == "ct" else [satir("partitions", var, [y for y, g in beklenen(bilgi).items() if y not in (var or {}) or (g and var[y] != g)])]
    out = icerde(tur, no, "/usr/sbin/sshd", "-T")
    r.append({**satir("ssh_password", out, [] if re.search(r"^passwordauthentication no$", out or "", re.M) else ["x"]), "text": ""})
    out = icerde(tur, no, "systemctl", "--failed", "--no-legend", "--plain")
    r.append(satir("services", out, [s.split()[0] for s in (out or "").splitlines() if s.split()][:10]))
    return r


def adres(tur, no):
    try:
        if tur == "ct":
            ag = api("/nodes/%s/lxc/%s/interfaces" % (dugum(), no))
        else:
            rc, out, _ = kos("qm", "guest", "cmd", no, "network-get-interfaces", sure=20)
            ag = json.loads(out) if not rc else []
    except (Hata, ValueError):
        ag = []
    for n in ag:
        if re.match(r"lo$|docker|br-|veth", str(n.get("name", ""))):
            continue
        for a in n.get("ip-addresses") or []:
            ip = str(a.get("ip-address", ""))
            if a.get("ip-address-type") in ("ipv4", "inet") and re.fullmatch(r"[0-9.]{7,15}", ip) and not ip.startswith(("127.", "169.254.")):
                return ip
    return ""


def parmak_izi(tur, no):
    out = icerde(tur, no, "cat", "/etc/ssh/ssh_host_ed25519_key.pub") or ""
    return anahtar_izi(out) if out.startswith("ssh-ed25519 ") else ""


def bitir(i):
    tur, no, m = konuk(i)
    bekle = int(os.environ.get("MOTOR_BEKLE", "300"))
    if tur != "vm" or not bizim(tur, m):
        raise Hata("%s KeyLab'ın açtığı bir VM değil, dokunulmadı." % no)
    c = ayar(tur, no)
    iso = ayar_isosu(c, no)
    if durum(no) == "running" and not yanit(no):
        raise Hata("VM %s açık ama yanıt vermiyor: kurulum sürüyor olabilir. Proxmox konsoluna bakın; kurulum bitince VM kendini kapatır." % no)
    if durum(no) != "running":
        rc, _, err = kos("qm", "start", no, sure=300)
        if rc:
            raise Hata("VM %s başlatılamadı: %s" % (no, sebep(err)))
    son = time.monotonic() + bekle
    while not yanit(no):
        if time.monotonic() > son:
            raise Hata("VM %s açıldı ama %d saniyede yanıt vermedi; ISO'lar yerinde bırakıldı. Proxmox konsoluna bakın: \"Continue with autoinstall?\" sorusu duruyorsa yes yazın, kurulum bitince yeniden deneyin." % (no, bekle))
        time.sleep(min(5, bekle / 5 + 0.01))
    if not set(beklenen(c["bilgi"])) <= set(bolumler(lsblk(no)) or {}):                     # canlı kurulum ortamında bu noktalar bağlı değildir
        raise Hata("VM %s yanıt veriyor ama kurulan bölümler görünmüyor; ISO'lar yerinde bırakıldı." % no)
    if iso:
        rc, _, err = kos("qm", "set", no, "--ide2", "none,media=cdrom", "--ide3", "none,media=cdrom")
        if rc or ayar_isosu(ayar("vm", no), no):
            raise Hata("ISO'lar VM'den çıkarılamadı: %s" % sebep(err))
        ayar_sil(iso)
        print("ISO'lar çıkarıldı, parola özetini taşıyan ayar ISO'su silindi.")
    print("VM %s kuruldu ve açık." % no)


def temiz(s):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(s))[:300]


def oku():
    o, r, fiziksel = ortam(), [], diskler()
    for tur, no, m in konuklar():
        acik = m.get("status") == "running"
        g = {"kind": tur, "id": no, "name": temiz(m.get("name") or ""), "running": acik, "mine": bizim(tur, m), "stage": "", "cores": tam(m.get("cpus")), "memory": tam(m.get("maxmem")) // 1024 ** 2,
             "memoryUsed": tam(m.get("mem")) // 1024 ** 2 if acik else 0, "disk": tam(m.get("maxdisk")) // GB, "uptime": tam(m.get("uptime")), "user": "", "ip": "", "key": "", "hostKey": "", "checks": [], "snapshots": snapshotlar(tur, no), "pending": bekleyen(tur, no), "unused": 0}
        d = ayar_oku(tur, no)
        ag = net_ayir(d.get("net0", "")) if tur == "ct" else {}
        g.update({"onboot": d.get("onboot") == "1", "net": temiz(ag.get("ip", "")), "gateway": temiz(ag.get("gw", "")), "bridge": temiz(ag.get("bridge", "")), "cd": next((temiz(b) for _, b in cd_surucu(d) if b != "none"), "") if tur == "vm" else "", "disks": ek_diskler(tur, d), "root": (acilis_diski(tur, d) or [None])[0], "nets": ag_kartlari(d), "startup": sira_oku(d), "note": not_oku(tur, no)})
        if g["mine"]:
            c = ayar(tur, no)
            cevap = acik and (tur == "ct" or yanit(no))
            if tur == "ct":
                g["stage"] = "ready" if c["bilgi"].get("hazir") else "broken"
            else:
                g["stage"] = ("installing" if acik and not cevap else "finish") if ayar_isosu(c, no) else "ready"
            g["user"], g["key"], g["ip"] = temiz(c["bilgi"].get("kullanici", "")), temiz(c["bilgi"].get("anahtar", "")), adres(tur, no) if cevap else ""
            if g["stage"] == "ready" and cevap:
                yerler = disk_klasorleri(no, d) if tur == "vm" else {}
                for x in g["disks"]:
                    x["path"] = x["path"] or temiz(yerler.get(x["name"], ""))
                disk = lsblk(no) if tur == "vm" else None
                g["hostKey"], g["checks"], g["unused"] = parmak_izi(tur, no), kontrol(tur, no, c["bilgi"], disk), kullanilmayan(disk)
        r.append(g)
    calisan = [g for g in r if g["running"]][:40]
    with ThreadPoolExecutor(4) as havuz:                                            # her biri ayrı pvesh çağrısıdır
        seri = list(havuz.map(grafik, ["/nodes/%s" % dugum()] + ["/nodes/%s/%s/%s" % (dugum(), KOMUT[g["kind"]][0], g["id"]) for g in calisan]))
    for g, s in zip(calisan, seri[1:]):
        g["series"] = s
    print(json.dumps({"schema": SEMA, "kvm": o["kvm"], "cluster": o["kume"], "cores": o["cekirdek"], "memory": o["bellek"], "next": str(api("/cluster/nextid")),
                      "stores": [{"name": ad, "free": b, "total": t} for ad, (b, t) in sorted(o["depo"].items())], "isos": sorted(o["iso"], reverse=True), "bridges": o["ag"], "networks": [{"name": ad, **k} for ad, k in o["kopru"].items()], "templates": [{"name": ad, "ready": bool(b)} for ad, b in sorted(sablonlar(o["sablon"]).items(), reverse=True)],
                      **{k: [{"name": ad, "free": b, "total": t} for ad, (b, t) in sorted(o[v].items())] for k, v in (("ctStores", "ct"), ("backupStores", "yedek"))},
                      "backups": yedekler(o["yedek"]), "node": sunucu_durumu(), "storages": depolar_diskleriyle(fiziksel), "hostDisks": fiziksel, "pools": zfs_havuzlari(fiziksel), "tasks": gorevler(), "series": seri[0], "cds": sorted(o["cd"]), "schedules": zamanlar(), "updates": guncellemeler(), "updateRemoves": kaldirilacaklar(), "update": guncelleme_durumu(), "newKernel": yeni_cekirdek(), "reopen": [{"kind": t, "id": n, "name": temiz(ad)} for t, n, ad in acilacaklar()], "guests": r}, ensure_ascii=False))


def main():
    i = json.loads(globals().get("ISTEK") or "{}")
    isler = {"oku": lambda: oku(), "denetle": lambda: ozet_yaz(denetle(i)), "kur": lambda: kur(i), "ctdenetle": lambda: ct_ozet(ct_denetle(i)), "ctkur": lambda: ct_kur(i), "bitir": lambda: bitir(i), "isoindir": lambda: iso_indir(i), "isosil": lambda: iso_sil(i), "guc": lambda: guc(i), "guctoplu": lambda: guc_toplu(i), "boyut": lambda: boyut(i), "sil": lambda: sil(i),
             **{k: lambda: snapshot(i) for k in ("al", "don", "snapsil")},
             "yedekal": lambda: yedek_al(i), "yedekac": lambda: yedek_ac(i), "yedekyaz": lambda: yedek_yaz(i), "yedeksil": lambda: yedek_sil(i),
             "ayarla": lambda: ayarla(i), "diskekle": lambda: disk_ekle(i), "kopyala": lambda: kopyala(i), "disksil": lambda: disk_sil(i), "diskbuyut": lambda: disk_buyut(i), "disktasi": lambda: disk_tasi(i), "kartekle": lambda: kart_ekle(i), "kartayarla": lambda: kart_ayarla(i), "kartsil": lambda: kart_sil(i), "depoekle": lambda: depo_ekle(i), "depodenetle": lambda: print("Parola sorulacak: %s (%s)." % depo_denetle(i, True)[:2]), "depoeklesmb": lambda: depo_ekle(i, True), "depoayarla": lambda: depo_ayarla(i), "depokaldir": lambda: depo_kaldir(i), "depoyoket": lambda: depo_yok_et(i), "diskhazirla": lambda: disk_hazirla(i), "disksifirla": lambda: disk_sifirla(i), "diskdegistir": lambda: disk_degistir(i), "zamanekle": lambda: zaman_ekle(i), "zamansil": lambda: zaman_sil(i), "zamanac": lambda: zaman_ac(i), "yedekkoru": lambda: yedek_koru(i), "sunucuguncelle": lambda: sunucu_guncelle(i), "sunucukapat": lambda: sunucu_kapat(i), "sunucuac": lambda: sunucu_ac(i)}
    if not os.path.isdir(KOK + "/etc/pve"):
        raise Hata("Bu sunucu Proxmox değil (/etc/pve yok).")
    if i.get("is") not in isler:
        raise Hata("Bilinmeyen işlem.")
    isler[i["is"]]()


try:
    main()
except Yarim as e:
    print(e, file=sys.stderr)
    sys.exit(3)
except Hata as e:
    sys.exit(str(e))
