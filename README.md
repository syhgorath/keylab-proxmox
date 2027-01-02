# proxmox

[KeyLab](https://github.com/syhgorath/keylab) için Proxmox VE paketi: sanal makineleri (VM) ve container'ları (CT) KeyLab'dan görmek, açıp kapatmak, snapshot'larını ve yedeklerini yönetmek ve Ubuntu Server VM'i kurmak. Proxmox'un kendi komutlarını (`pvesh`, `qm`, `pct`) SSH üzerinden çalıştırır; API anahtarı ya da ek servis gerekmez.

> Bağımsız bir projedir. Proxmox, Proxmox Server Solutions GmbH'nin tescilli markasıdır; bu paketin o şirketle bağı yoktur.

## Gerekenler

- KeyLab 4.0.18 ya da üstü
- Tek sunuculu Proxmox VE 9 (profil: `debian-13`), sudo yetkili bir SSH hesabı
- Yeni VM için: sunucuda Ubuntu Server (live-server amd64) ISO'su ve açık donanım sanallaştırması

## Eylemler

| Eylem | Etki | Onay | Ne yapar |
|---|---|---|---|
| `status` | salt okunur | yok | konukları, depoları, ISO'ları ve ağ köprülerini okur |
| `power` | değiştirir | e/h | tek konuğu başlatır, kapatır, yeniden başlatır ya da zorla durdurur |
| `power_many` | değiştirir | e/h | seçilen konukları birlikte başlatır ya da kapatır |
| `resize` | değiştirir | e/h | tek konuğun işlemcisini, belleğini değiştirir, diskini büyütür |
| `vm_create` | değiştirir | e/h | yeni Ubuntu VM'i açar, kurulumu başlatır |
| `vm_finish` | değiştirir | e/h | kurulan VM'i doğrular, ISO'ları çıkarır |
| `ct_create` | değiştirir | e/h | şablondan Debian ya da Ubuntu container açar, kullanıcısını ve SSH'ını kurar |
| `snapshot` | değiştirir | e/h | konuğun disklerinin ve ayarlarının o anki hâlini saklar |
| `snapshot_rollback` | **geri alınamaz** | sunucu adı yazılır | konuğu snapshot'taki hâline döndürür |
| `snapshot_delete` | değiştirir | e/h | tek snapshot'ı siler |
| `backup` | değiştirir | e/h | konuğun yedeğini seçilen depoya alır |
| `backup_restore` | değiştirir | e/h | yedeği ayrı bir konuk olarak açar |
| `backup_overwrite` | **geri alınamaz** | sunucu adı yazılır | yedeği alındığı konuğun üstüne yazar |
| `backup_delete` | **geri alınamaz** | sunucu adı yazılır | tek yedeği siler |
| `backup_protect` | değiştirir | e/h | yedeğin silinme korumasını açar ya da kaldırır |
| `iso_download` | değiştirir | e/h | seçilen depoya en yeni Ubuntu Server ISO'sunu indirir |
| `iso_delete` | değiştirir | e/h | kullanılmayan Ubuntu Server ISO'sunu siler |
| `settings` | değiştirir | e/h | sunucuyla birlikte başlama, container adresi, VM'e takılı ISO |
| `disk_add` | değiştirir | e/h | yeni, boş disk ekler |
| `disk_delete` | **geri alınamaz** | sunucu adı yazılır | kapalı konuğun ek diskini siler |
| `disk_grow` | değiştirir | e/h | ek diski büyütür |
| `disk_move` | değiştirir | e/h | diski başka depoya taşır |
| `net_add` | değiştirir | e/h | ağ kartı ekler |
| `net_set` | değiştirir | e/h | ağ kartının köprüsünü, VLAN'ını, bağlantısını değiştirir |
| `net_delete` | değiştirir | e/h | ağ kartını siler |
| `storage_add` | değiştirir | e/h | NFS, parolasız SMB ya da klasör deposu ekler |
| `storage_add_smb` | değiştirir | e/h | Kullanıcılı SMB deposu ekler; parola terminalde sorulur |
| `storage_set` | değiştirir | e/h | Deponun içeriğini değiştirir, açar ya da kapatır |
| `storage_remove` | değiştirir | e/h | Depoyu Proxmox'tan kaldırır; dosyalar durur |
| `storage_destroy` | siler | sunucu adı | depoyu içindekilerle ve diskiyle siler |
| `pool_disk_replace` | değiştirir | e/h | ZFS havuzunun sorunlu diskinin yerine boş diski koyar |
| `host_disk_init` | değiştirir | e/h | sunucunun boş diskini biçimler, depo olarak ekler (ext4, LVM-thin, ZFS) |
| `host_disk_wipe` | siler | sunucu adı | sunucunun kullanılmayan diskini sıfırlar |
| `clone` | değiştirir | e/h | kapalı konuğun tam kopyasını açar |
| `backup_schedule` | değiştirir | e/h | zamanlanmış yedek açar |
| `backup_schedule_delete` | değiştirir | e/h | zamanlamayı siler, yedekler durur |
| `backup_schedule_set` | değiştirir | e/h | zamanlamayı duraklatır ya da sürdürür |
| `host_update` | değiştirir | sunucu adı yazılır | Proxmox sunucusunun bekleyen paketlerini kurar, yeniden başlatmaz |
| `host_reboot` | değiştirir | sunucu adı yazılır | konukları kapatır, sunucuyu yeniden başlatır, önceden açık olanları açar |
| `host_resume` | değiştirir | e/h | yeniden başlatma yarıda kaldıysa önceden açık olanları açar |
| `delete` | **geri alınamaz** | sunucu adı yazılır | KeyLab'ın açtığı, kapalı VM ya da container'ı diskleriyle siler |

Kurallar, istek biçimleri ve çıktı: [docs/sema.md](docs/sema.md).

## Nasıl çalışır

Bütün iş tek dosyadadır: `roles/proxmox_motor/files/motor.py`. Playbook'lar yalnız hangi işin yapılacağını söyler. VM ve CT aynı yoldan geçer; yeni bir iş motora bir işlev, bildirime bir eylem olarak eklenir.

## Geliştirme

```bash
bash scripts/local-test.sh full
```

Yandaki `sshpocket` klasöründeki KeyLab kaynağını derleyip paketi onunla da denetler (`KEYLAB_DIR` ile değişir). Testler sahte Proxmox komutlarıyla koşar, sunucuya bağlanmaz. Yayın: `scripts/release-publish.sh`.

## Lisans

[LICENSE](LICENSE)
