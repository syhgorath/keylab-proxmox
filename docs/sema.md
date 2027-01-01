# Şema ve kurallar

## Çıktı: `proxmox.json`

Her eylem sonunda Proxmox yeniden okunur ve sonuç kontrolcüde `<proxmox_scan_dir>/<host>/proxmox.json` dosyasına yazılır (0600; her okuma öncekinin yerine geçer). Değerler sunucudan ve VM'lerin içinden gelir, **güvenilmezdir**: okuyan uygulama denetlemeli ve kaçışlamalıdır. Bilinmeyen alan yok sayılır; var olan alanın anlamı değişirse `schema` artar.

| Alan | Anlamı |
|---|---|
| `schema` | `1` |
| `kvm`, `cluster` | donanım sanallaştırması açık mı, sunucu bir kümede mi |
| `cores`, `memory` | sunucunun çekirdek sayısı, belleği (GB) |
| `next` | boş ilk konuk numarası |
| `stores[]` | VM diski tutabilen etkin depolar: `name`, `free`, `total` (GB) |
| `isos[]`, `bridges[]` | Ubuntu Server ISO'ları, ağ köprüleri |
| `guests[]` | konuklar (kalıplar hariç), numara sırasıyla |

Konuk: `kind` (`vm`/`ct`), `id`, `name`, `running`, `mine` (KeyLab açtı mı), `cores`, `memory` ve `memoryUsed` (MB), `disk` (GB), `uptime` (sn), `snapshots[]` (yeniden eskiye; `name`, `time`: Unix sn, `ram`: bellek de kayıtlı mı, `ready`: yarım kalmamış). Yalnız `mine` olanlarda dolu: `stage` (`installing`, `finish`: kurulum ISO'ları takılı, `ready`), `user`, `ip`, `key` (VM'e konan SSH anahtarının parmak izi), `hostKey` (SSH sunucu anahtarının parmak izi), `checks[]` (`id`: `partitions`, `ssh_password`, `services`; `result`: `ok`, `problem`, `unreadable`; `text`).

## Hedef: `proxmox_guest`

`tür numara ad`, örneğin `vm 105 web1`. Motor önce o numaranın adına bakar; liste okunduktan sonra değiştiyse hiçbir şey yapmaz.

## Güç: `proxmox_power`

`start`, `shutdown` ve `reboot` (en çok 120 sn beklenir), `stop` (fiş çekmek gibidir). KeyLab'ın açmadığı konuklarda da çalışır. Zaten istenen durumdaki konuğa dokunulmaz.

## Yeni VM: `proxmox_vm_spec`

Boşlukla ayrılmış `alan=değer` çiftleri; hepsi gereklidir:

`no ad kullanici tur cekirdek bellek disk depo iso ag duzen`

- `bellek` ve `disk` GB'dir. Çekirdek ve bellek sunucuda olandan fazla olamaz; **en küçük disk ve bellek sınırı yoktur**, depodaki boş yer de denetlenmez (ince ayrılan depolarda disk yer kaplamaz). Yetmeyen değerde kurulum yarıda kalır.
- `duzen=lvm`: ek olarak `root var log audit vartmp home swap` (GB). `/boot/efi` 1 GB ve `/boot` 2 GB sabittir, LVM'de en az 1 GB boş kalır.
- `duzen=tek`: `/boot/efi` (512 MB) ve tek kök bölümü; swap yoktur.
- `tur` (`docker`, `sunucu`) yalnız kayıttır: Docker kurulmaz.

`proxmox_vm_key` yalnız tür ve gövdeden oluşan SSH açık anahtarıdır.

Sıra: istek denetlenir (bir şey yazılmaz) → parola terminalde iki kez sorulur → `openssl passwd -6` özetiyle küçük bir ayar ISO'su (`keylab-ayar-<no>.iso`, 0600) yazılır → VM `keylab-vm` etiketiyle açılır. Kurulum programı Proxmox konsolunda bir kez `yes` bekler, bitince VM kapanır.

`vm_finish` VM'i açar, kurulan bölümleri içeriden görür, ancak ondan sonra ISO'ları çıkarır ve ayar ISO'sunu siler.

## Snapshot: `proxmox_snapshot`

`proxmox_snapshot` snapshot'ın adıdır: harfle başlar, 2-40 karakter, harf, rakam, `-` ve `_`; `current`, `pending` ve `vzdump` Proxmox'undur. Üç eylem de VM'de ve CT'de, KeyLab'ın açmadığı konuklarda da çalışır.

- `snapshot`: `qm|pct snapshot`. Bellek kaydedilmez, konuk kapanmaz. Kurulumu tamamlanmamış KeyLab VM'inde alınmaz: o snapshot silinecek ayar ISO'suna bağlı kalırdı.
- `snapshot_rollback`: `qm|pct rollback`. Snapshot'tan sonraki değişiklikler silinir. Çalışan konuk durdurulur ve dönüşten sonra yeniden başlatılır (`--start 1`); kapalı olan kapalı kalır, belleği de kayıtlı snapshot'ı Proxmox kendisi başlatır.
- `snapshot_delete`: `qm|pct delsnapshot`.

Deponun snapshot desteklemesi gerekir (LVM-thin, ZFS, qcow2 destekler). ZFS'te yalnız en yeni snapshot'a dönülür. Snapshot yedek değildir: konukla aynı depoda durur.

## Silme: `delete`

Yalnız `keylab-vm` etiketli, **kapalı** VM silinir (`qm destroy --purge`): diskleri ve snapshot'ları gider, alınmış yedeklere dokunulmaz. Proxmox'ta korumalı işaretlenen VM silinmez. Container silinmez.

## Bilinen sınırlar

- Yeni VM yalnız Ubuntu Server amd64, UEFI, tek disk, DHCP; kümede açılmaz.
- Ayar ISO'su `vm_finish` koşana kadar depoda durur ve parola özetini içerir (yalnız root okur).
- `keylab-vm` etiketli bir VM Proxmox'ta kopyalanırsa kopya da KeyLab'ın sayılır.
- Gerçek Proxmox VE 9.3'te ayrı bölümlü kurulum denendi; başlatma ve kapatma da çalıştı. Silme, snapshot ve tek bölümlü kurulum henüz yalnız sahte komutlarla.
