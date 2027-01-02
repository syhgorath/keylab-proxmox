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
| `ctStores[]`, `backupStores[]` | container diski ve yedek tutabilen depolar, `stores[]` biçiminde |
| `backups[]` | yedekler, yeniden eskiye: `vol` (Proxmox'taki adı), `kind`, `guest` (numara), `time` (Unix sn), `size` (MB), `note` (ilk satır), `protected` |
| `templates[]` | container şablonları (Debian 12+, Ubuntu 22.04+; standard, amd64): `name`, `ready` (sunucuya indirilmiş mi) |
| `networks[]` | ağ köprüleri: `name`, sunucunun o köprüdeki adresi `cidr` ve `gateway` (yoksa boş) |
| `series` | sunucunun son 24 saati: `cpu[]`, `memory[]`, 30 dakikalık 48 yüzde; ölçüm yoksa -1. Çalışan konuklarda da (en çok 40) aynı alan vardır |
| `cds[]` | VM'e takılabilen bütün ISO'lar |
| `schedules[]` | zamanlanmış yedekler: `id`, `on`, `when`, `store`, `guests[]`, `all`, `keep` (son kaç yedek; 0: belirtilmemiş), `next` (Unix sn) |
| `updates[]` | bekleyen paketler: `name`, `from`, `to`; en çok 300, alınamazsa `null`. Listeyi Proxmox günde bir yeniler |
| `updateRemoves[]` | güncelleme kurulursa kaldırılacak paketler; hesaplanamazsa `null` |
| `update` | KeyLab'dan başlatılan son sunucu güncellemesi: `running`, `ok`, `end` (Unix sn), `kept[]` (korunan ayar dosyaları), `log[]` (hatada son satırlar); hiç yoksa `null` |
| `newKernel` | kurulu ama yeniden başlatma bekleyen çekirdek; yoksa ya da çekirdek sabitlenmişse boş |
| `reopen[]` | sunucu yeniden başlamadan önce açık olup şimdi kapalı duran konuklar (`kind`, `id`, `name`); kayıt 24 saat geçerlidir |
| `isos[]`, `bridges[]` | Ubuntu Server ISO'ları, ağ köprüleri |
| `node` | sunucunun son ölçümü: `cpu` (%), `memory`, `memoryUsed` (MB), `disk`, `diskUsed` (kök disk, GB), `uptime` (sn), `version`; alınamazsa `null` |
| `storages[]` | bütün depolar: `name`, `type`, `active`, `free`, `total` (GB), `iso` (ISO tutabilir mi), `off` (kapatılmış), `where` (paylaşım ya da klasör), `content[]`, `used[]` (diski, ISO'su ya da snapshot'ı burada olan konuklar), `disks[]` (depo diskini tek başına kullanıyorsa diskleri; yalnız bunlar `storage_destroy` ile silinir) |
| `hostDisks[]` | sunucunun fiziksel diskleri (okunamadıysa null): `path`, `id` (disk ya da içeriği değişince değişir), `model`, `serial`, `kind`, `size` (GB), `bytes`, `health`, `used` (boşsa disk boş), `where[]` (bağlı olduğu ya da açılışta bağlanacağı yer, LVM grubu), `guests[]` (diski doğrudan kullanan konuklar), `busy` (çekirdek kullanıyor) |
| `pools[]` | ZFS havuzları (okunamadıysa null): `name`, `state` (`ONLINE`, `DEGRADED`, …), `resilver` (eşitleme yüzdesi; sürmüyorsa -1), `lost` (kalıcı veri hatası var), `root` (sunucunun açılış havuzu), `need` (yeni diskin en az boyutu, bayt; bilinmiyorsa 0), `bad[]` (sorunlu diskler: `path`, `state`, `errors`, `guid` (ZFS'in disk numarası; değiştirilemeyen diskte boş), `disk` (`hostDisks[].path`; disk yerinde değilse boş)) |
| `tasks[]` | Proxmox'un son 30 görevi, yeniden eskiye: `type`, `id`, `user`, `start`, `end` (Unix sn; sürüyorsa 0), `status` (`OK`, `WARNINGS: n`, hata metni; sürüyorsa boş) |
| `guests[]` | konuklar (kalıplar hariç), numara sırasıyla |

Konuk: `kind` (`vm`/`ct`), `id`, `name`, `running`, `mine` (KeyLab açtı mı), `cores`, `memory` ve `memoryUsed` (MB), `disk` (GB), `uptime` (sn), `snapshots[]` (yeniden eskiye; `name`, `time`: Unix sn, `ram`: bellek de kayıtlı mı, `ready`: yarım kalmamış), `pending` (yeniden başlatınca geçerli olacak ayar var mı), `onboot` (sunucuyla birlikte başlar), `net`, `gateway`, `bridge` (container'ın ilk ağ kartı; `net` `dhcp` ya da önekli adres), `cd` (VM'e takılı ISO), `nets[]` (`name`: net0…, `mac`, `bridge`, `vlan` (0: yok), `up`: bağlı mı, `address`: container'da), `disks[]` (ek diskler: `name`, `size` GB, `path`, `store`), `root` (açılış diski, aynı alanlarla; anlaşılamadıysa null), `startup` (`order`, `up`, `down`; yazılmamışsa -1), `note` (açıklama, KeyLab'ın kaydı çıkarılmış, en çok 2000 karakter), `unused` (KeyLab'ın kurduğu, açık VM'de diskin hiçbir bölüme katılmamış alanı, GB). Yalnız `mine` olanlarda dolu: `stage` (`installing`, `finish`: kurulum ISO'ları takılı, `ready`, `broken`: yarım kalmış container), `user`, `ip`, `key` (VM'e konan SSH anahtarının parmak izi), `hostKey` (SSH sunucu anahtarının parmak izi), `checks[]` (`id`: `partitions`, `ssh_password`, `services`; `result`: `ok`, `problem`, `unreadable`; `text`).

## Hedef: `proxmox_guest`

`tür numara ad`, örneğin `vm 105 web1`. Motor önce o numaranın adına bakar; liste okunduktan sonra değiştiyse hiçbir şey yapmaz.

## Güç: `proxmox_power`

`start`, `shutdown` ve `reboot` (en çok 120 sn beklenir), `stop` (fiş çekmek gibidir). KeyLab'ın açmadığı konuklarda da çalışır. Zaten istenen durumdaki konuğa dokunulmaz.

## Boyut: `proxmox_size`

`cekirdek=4 bellek=8192 disk=100`: bellek MB, disk GB, hepsi **yeni toplam** değerdir. Yalnız yazılanlar değişir; en az biri gerekir. Hepsi önce denetlenir, sonra uygulanır.

- Çekirdek ve bellek sunucuda olandan fazla olamaz. Çok soketli VM'de çekirdek sayısı soket sayısının katı olmalıdır; `vcpus` ya da (container'da) `cpulimit` ayarlıysa çekirdek değiştirilmez.
- Çalışan VM'de işlemci ve bellek `power reboot` ile ya da kapatıp açınca geçerli olur; VM'in içinden yeniden başlatmak yetmez. Container'da hemen geçerli olur, bu yüzden bellek o an kullanılanın altına indirilmez.
- Disk: container'da `rootfs`, VM'de açılış diski. Yalnız büyür. Container'ın dosya sistemi de büyür; KeyLab'ın kurduğu VM açıksa içindeki bölüm de büyür: tek bölümde `/`; ayrı bölümlerde `tur=docker` ise `/var`, değilse `/`. VM kapanmaz. Başka VM'lerin içine dokunulmaz.
- `bolum` (tek başına): disk değişmeden, KeyLab'ın kurduğu açık VM'de diskin sonundaki boş alanı aynı kuralla bölüme katar.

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

## Yeni container: `proxmox_ct_spec`

Boşlukla ayrılmış, hepsi gerekli çiftler: `no ad kullanici cekirdek bellek disk depo sablon ag` (`bellek` **MB**, `disk` GB, `sablon` `templates[].name`). SSH anahtarı `proxmox_vm_key` ile verilir. Sabit adres için ikisi birlikte eklenir: `ip=192.168.1.50/24 gw=192.168.1.1`; yoksa DHCP kullanılır. Ad sunucusu Proxmox'unkidir. Adres başka bir konuğa verilmişse ya da ping'e yanıt veriyorsa container açılmaz; ping'e kapalı cihazlar böyle yakalanamaz.

Sıra: istek denetlenir → parola terminalde iki kez sorulur → şablon yoksa `pveam download` ile iner (özetini Proxmox doğrular) → yetkisiz (unprivileged), `nesting=1` container `keylab-ct` etiketiyle açılır ve başlatılır → içinde sudo yetkili kullanıcı, parola ve SSH anahtarı kurulur; SSH'ta parola ve root girişi kapatılır. Şablonda sudo yoksa (Debian) apt ile kurulur, bunun için container'ın internete çıkması gerekir. Adımlardan biri düşerse container `broken` görünür; silinip yeniden açılır.

Parola özeti `pct exec`'in stdin'inden gider, sunucunun komut satırlarında görünmez.

## ISO indirme: `proxmox_iso`

Ubuntu sürümü (`26.04`, `24.04`); depo `proxmox_store`. Dosya adı ve SHA256 özeti `https://releases.ubuntu.com/<sürüm>/SHA256SUMS`'tan okunur, en yeni ara sürüm seçilir. İndirmeyi ve özet denetimini Proxmox yapar (`download-url`); özeti tutmayan dosya yerine konmaz. Dosya zaten varsa bir şey yapılmaz, depoda 4 GB'tan az yer varsa durulur. Başka bir adres verilemez.

`iso_delete` aynı değişkende silinecek ISO'yu alır (`isos[]`'tan: `local:iso/ubuntu-26.04-live-server-amd64.iso`) ve `pvesm free` ile siler. Yalnız Ubuntu Server ISO'su silinir. Proxmox silerken kullanımına bakmadığı için önce bütün VM ayarları, kümedeki öbür sunucularınki de, taranır: ISO takılıysa, bekleyen değişiklikte ya da bir snapshot'ta geçiyorsa silinmez.

## Toplu güç: `power_many`

`proxmox_power` `start` ya da `shutdown`, `proxmox_setting` `konuk=101:web1,102:dns` olur. Önce hepsi denetlenir: biri yoksa, adı değişmişse ya da kurulumu bitmemişse hiçbirine dokunulmaz. Proxmox'un `startall` ve `stopall --force-stop 0` işlemleriyle, açılış sırasına göre yapılır. Biri açılmaz ya da 180 saniyede kapanmazsa işlem yarım kalır, hangisi olduğu yazılır.

## Ayar, disk, kopya: `proxmox_setting`

Boşlukla ayrılmış çiftler; yazılmayan değişmez. Kurulumu bitmemiş KeyLab konuğuna dokunulmaz.

- `settings`: `acilis=1|0`; container'da `ip=dhcp` ya da `ip=192.168.1.50/24 gw=192.168.1.1` (`net0`, çalışırken de değişir, doluluk denetimi yeni container'daki gibidir); VM'de `iso=yok` ya da `cds[]`'ten bir ISO. `sira=2`, `bekle=30`, `kapan=60`: Proxmox'un açılış sırası, sonrakinden önce beklenecek süre ve kapanma için tanınan süre (saniye; `yok` siler). `not=<base64url>`: açıklama, UTF-8 olarak en çok 600 bayt; `-` siler. KeyLab'ın kurulum kaydı açıklamanın ilk satırında korunur.
- `disk_add`: boyut `proxmox_size`'da (`disk=20`), depo `proxmox_store`'da. Container'da `yol=/mnt/veri` gerekir; klasör boş ya da yok olmalı. VM'de `yol` isteğe bağlıdır ve yalnız KeyLab'ın kurduğu, açık VM'de verilir: disk ext4 biçimlendirilir, klasöre bağlanır, `/etc/fstab`'a `nofail` ile yazılır (disk sonradan silinse de VM açılır). `yol` yoksa disk boş ve biçimlendirilmemiş gelir.
- `clone`: `ad=web2`, depo `proxmox_store`'da. Konuk kapalı olmalı. Tam kopyadır. KeyLab'ın kurduğu konuğun kopyası ağ bağlantısı kesik olarak bir kez açılır, içinde `/etc/machine-id`, SSH sunucu anahtarı, ağ ayarında yazılı MAC adresi ve ad yenilenir, kapatılır. Yenilenemezse kopya durur ve uyarı yazılır. KeyLab'ın kurmadığı konuğun içine dokunulmaz.
- `disk_delete`: `disk=scsi1 gb=500` (`disks[]`'ten). Konuk kapalı olmalı; boyut tutmazsa, disk snapshot'ta geçiyorsa ya da konuğun kendi diski değilse silinmez. Açılış diski silinemez. Geri alınamaz.
- `disk_grow`: `disk=scsi1 gb=5 yeni=10`. Yalnız ek disk ve yalnız büyütme. KeyLab'ın bağladığı disk açık VM'de klasörüyle birlikte büyür; yalnız dosya sistemi kaldıysa `yeni=gb` ile yinelenir. Container'da dosya sistemini Proxmox büyütür.
- `disk_move`: `disk=scsi0 gb=80` (`disks[]` ya da `root`), hedef depo `proxmox_store`'da. VM açıkken de taşınır, container kapalı olmalı. Snapshot'ta geçen ya da konuğun kendi olmayan disk taşınmaz. Hedefteki boş yer denetlenmez. Klasör ve ağ deposunda VM diski qcow2 olur: orada snapshot yalnız onunla alınır. Eski kopya silinir; silinemezse uyarı yazılır.
- `net_add`: `ag=vmbr1 vlan=20`; container'da isteğe bağlı `ip=dhcp` ya da `ip=10.0.0.5/24` (ağ geçidi yalnız ilk kartta, `settings` ile). VM'e virtio kart takılır; içindeki ağ ayarına dokunulmaz.
- `net_set`: `kart=net0 mac=… ag=vmbr1 vlan=20|yok bagli=1|0`; yazılmayan değişmez, kartın öbür ayarları korunur. MAC (`nets[]`'ten) tutmazsa durur.
- `net_delete`: `kart=net1 mac=…`.
- `storage_add`: `tur=nfs ad=nas sunucu=192.168.1.5 yol=/yedek icerik=backup,iso` (`backup`, `iso`, `vztmpl`, `images`, `rootdir`); `tur=smb … paylasim=yedek` (kullanıcısız paylaşım); `tur=klasor ad=disk1 yol=/mnt/disk1 …`. Bağlanamazsa Proxmox eklemeyi geri alır. Klasör sunucuda var olmalı, sistem klasörü olamaz; ayrı bir diskteyse `is_mountpoint` yazılır: disk takılı değilken Proxmox kök diske yazmaz.
- `storage_add_smb`: `tur=smb … paylasim=yedek kullanici=ayse`. Parola istek denetlendikten sonra terminalde sorulur, `pvesm --password`'a stdin'den verilir; Proxmox onu `/etc/pve/priv/storage/<ad>.pw` dosyasında saklar.
- `storage_set`: `ad=nas icerik=backup,iso acik=1`; yazılmayan değişmez, tanınmayan içerik türleri (`snippets`, `import`) korunur. Kullanılan içerik çıkarılmaz, kullanılan depo kapatılmaz.
- `storage_destroy`: `ad=disk1 yedek=3`. Depoyu, içindekileri ve diskini siler. Sahipsiz bile olsa makine diski, korumalı yedek, aynı diskteki başka depo ya da yedek sayısının değişmesi durdurur.
- `pool_disk_replace`: `havuz=ayna eski=<pools[].bad[].guid> disk=/dev/sdd kimlik=<hostDisks[].id>`. Yalnız sorunlu disk, yalnız boş disk; açılış havuzunda ve eşitleme sürerken reddedilir. Eşitlemenin bitmesini beklemez.
- `host_disk_init`: `disk=/dev/sdb kimlik=<hostDisks[].id> tur=ext4|lvmthin|zfs ad=disk1`. ZFS aynası için `disk2=/dev/sdc kimlik2=…` (boyut farkı en çok 16 MB). Yalnız boş disk; ext4 `/mnt/pve/<ad>` altına bağlanır. Yarıda kalırsa Proxmox'un ayırdığı kapalı depo kaydı kaldırılır.
- `host_disk_wipe`: `disk=/dev/sdb kimlik=…`. `busy`, `guests[]` dolu ya da `where[]` bir depoya aitse durur (disk o an bağlı olmasa da).
- `storage_remove`: `ad=nas`. Yalnız kayıt silinir, dosyalar durur; NFS ve SMB'de bağlantı da ayrılır. Bir konuk ya da zamanlanmış yedek kullanıyorsa, süren görev varsa ya da depo `local` ise kaldırılmaz.

## Sunucu: güncelleme ve yeniden başlatma

- `host_update`: `proxmox_setting` `kaldir=yok` ya da `kaldir=a,b` olur: kullanıcının gördüğü `updateRemoves[]`. Sıra: süren iş denetlenir → `apt-get update` (bir depo bile alınamazsa durur) → kurmadan denenir; onaylanmamış bir paket kaldırılacaksa durur → `apt-get dist-upgrade`, `keylab-guncelleme` adlı geçici systemd biriminde. Kayıt `/var/log/keylab-guncelleme.log`, sonuç `/var/lib/keylab-proxmox/guncelleme`. Ayar dosyalarında `--force-confold` kullanılır. Ana sürüm geçişi yapılmaz; paket depolarına dokunulmaz.
- `host_reboot`: süren görev (`tasks --source active`, açık konsollar hariç), güncelleme, yarım paket kurulumu ya da kurulan bir VM varsa başlamaz; kümede çalışmaz. Açık konuklar `/var/lib/keylab-proxmox/acilacak.json`'a yazılır ve `stopall --force-stop 0` ile kapatılır. Biri kapanmazsa kapananlar açılır, sunucuya dokunulmaz. Sonra sunucu yeniden başlatılır, en çok 20 dakika beklenir, Proxmox'un kendi açılışı bitince yazılanlar `startall` ile, açılış sıralarıyla açılır.
- `host_resume`: yalnız son adım; bağlantı yeniden başlatma sırasında koptuysa kullanılır.

## Zamanlanmış yedek: `proxmox_schedule`

`backup_schedule`: `gun=her|mon,wed saat=03:00 sakla=7 konuk=hepsi|101,102`, depo `proxmox_store`'da. Proxmox'ta `keylab-<n>` kimlikli görev açılır. `sakla` Proxmox'un `keep-last` kuralıdır: o depodaki korumasız eski yedekleri, elle alınanları da, siler. `backup_schedule_delete` yalnız `keylab-<n>` siler; alınmış yedekler durur. `backup_schedule_set` (`acik=1|0`, `proxmox_setting`'de) aynı kimliği duraklatır ya da sürdürür.

## Snapshot: `proxmox_snapshot`

`proxmox_snapshot` snapshot'ın adıdır: harfle başlar, 2-40 karakter, harf, rakam, `-` ve `_`; `current`, `pending` ve `vzdump` Proxmox'undur. Üç eylem de VM'de ve CT'de, KeyLab'ın açmadığı konuklarda da çalışır.

- `snapshot`: `qm|pct snapshot`. Bellek kaydedilmez, konuk kapanmaz. Kurulumu tamamlanmamış KeyLab VM'inde alınmaz: o snapshot silinecek ayar ISO'suna bağlı kalırdı.
- `snapshot_rollback`: `qm|pct rollback`. Snapshot'tan sonraki değişiklikler silinir. Çalışan konuk durdurulur ve dönüşten sonra yeniden başlatılır (`--start 1`); kapalı olan kapalı kalır, belleği de kayıtlı snapshot'ı Proxmox kendisi başlatır.
- `snapshot_delete`: `qm|pct delsnapshot`.

Deponun snapshot desteklemesi gerekir (LVM-thin, ZFS, qcow2 destekler). ZFS'te yalnız en yeni snapshot'a dönülür. Snapshot yedek değildir: konukla aynı depoda durur.

## Yedek: `proxmox_backup`, `proxmox_store`

`proxmox_backup`, `backups[].vol` değeridir; motor onu sunucudaki listede bulamazsa durur. Dosya yedekleri ve Proxmox Backup Server yedekleri tanınır.

- `backup`: `vzdump --mode snapshot --compress zstd --remove 0`. Konuk kapatılmaz; deponun saklama kuralı uygulanmaz, yani eski yedek silinmez. Container'ın deposu snapshot desteklemiyorsa Proxmox onu kısa süre duraklatır. Proxmox'ta bildirim ayarlıysa gönderilir.
- `backup_restore`: yedeğin eski numarası boşsa o numarayla ve aynı ağ adresiyle (MAC) açılır. Doluysa yeni numara ve yeni MAC verilir; adı da kullanılıyorsa sonuna numara eklenir. KeyLab'ın kurduğu VM yeni numarayla açılınca kimliği `clone`'daki gibi yenilenir; eski MAC yedeğin içinden okunur. Diskler `proxmox_store` deposunda açılır, konuk başlatılmaz.
- `backup_overwrite`: yalnız yedeğin alındığı, **kapalı** konuğun üstüne yazar; diskleri ve snapshot'ları gider. Ek diski ya da bağlı klasörü (`mp0`…) olan container reddedilir, çünkü Proxmox onları da siler.
- `backup_delete`: `pvesm free`. Korumalı yedek silinmez.
- `backup_protect`: `koru=1|0`, `proxmox_setting`'de. Korunan yedeği zamanlanmış yedeğin `keep-last` kuralı da silmez.

Yedek ve geri yükleme SSH bağlantısı açıkken sürer (en çok 12 saat); bağlantı koparsa iş yarıda kalabilir.

## Silme: `delete`

Yalnız `keylab-vm` etiketli VM ve `keylab-ct` etiketli container, **kapalıyken** silinir (`qm|pct destroy --purge`): diskleri ve snapshot'ları gider, alınmış yedeklere dokunulmaz. Proxmox'ta korumalı işaretlenen silinmez.

## Bilinen sınırlar

- Yeni VM yalnız Ubuntu Server amd64, UEFI, tek disk, DHCP; kümede açılmaz.
- Ayar ISO'su `vm_finish` koşana kadar depoda durur ve parola özetini içerir (yalnız root okur).
- Yeni container yetkisizdir, yalnız IPv4 alır; Docker için VM önerilir.
- `keylab-vm` ya da `keylab-ct` etiketli bir konuk Proxmox'ta kopyalanırsa kopya da KeyLab'ın sayılır.
- Gerçek Proxmox VE 9.3'te ayrı bölümlü kurulum denendi; başlatma ve kapatma da çalıştı. Silme, boyut, snapshot, yedek, container açma ve tek bölümlü kurulum henüz yalnız sahte komutlarla.
