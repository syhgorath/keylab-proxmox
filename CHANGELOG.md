# Değişiklik günlüğü

Bu dosya [Keep a Changelog](https://keepachangelog.com/tr/1.1.0/) biçimini ve [Anlamsal Sürümleme](https://semver.org/lang/tr/) kullanır.

## [Yayımlanmamış]

## [0.1.0] - 2027-01-01

KeyLab 4.0.18 ya da üstü gerekir.

### Eklendi
- **Liste (`status`):** Proxmox'taki sanal makineler ve container'lar; durumları, işlemci, bellek, disk, çalışma süresi. Hiçbir şeyi değiştirmez.
- **Genel durum:** aynı okumada sunucunun işlemci, bellek ve disk kullanımı, depoların doluluğu ve Proxmox'un son görevleri.
- **ISO indirme (`iso_download`):** en yeni Ubuntu Server ISO'sunu seçilen depoya indirir, özetini doğrular.
- **ISO silme (`iso_delete`):** Ubuntu Server ISO'sunu siler; bir VM'e takılıysa ya da bir snapshot'ta kullanılıyorsa silmez ve hangisi olduğunu yazar.
- **Ayarlar (`settings`):** sunucuyla birlikte başlama, var olan container'ın adresi (DHCP ya da sabit IP), VM'e ISO takma ve çıkarma.
- **Açılış sırası ve açıklama (`settings`):** konuğun Proxmox açılış sırası, bekleme süreleri ve açıklaması değişir; KeyLab'ın kurulum kaydı korunur.
- **Toplu güç (`power_many`):** seçilen konukları açılış sırasıyla başlatır ya da düzgünce kapatır.
- **Ek disk (`disk_add`):** container'a ve KeyLab'ın kurduğu açık VM'e seçilen klasöre bağlı disk, diğer VM'lere boş disk ekler. VM kapatılmadan bağlanır; yarıda kalan disk yeniden denemede kullanılır. Okuma, diskin bağlı olduğu klasörü de yazar; silinen diskin klasörü yeniden kullanılabilir.
- **Ek disk büyütme (`disk_grow`):** diski büyütür; KeyLab'ın bağladığı diskte klasör de VM kapatılmadan büyür.
- **Disk taşıma (`disk_move`):** VM'in ya da container'ın diskini başka depoya taşır; VM açık kalabilir.
- **Ek disk silme (`disk_delete`):** kapalı konuğun ek diskini siler; açılış diskine ve snapshot'ta geçen diske dokunmaz.
- **ZFS disk değiştirme (`pool_disk_replace`):** havuzun sorunlu diskinin yerine boş diski koyar, eşitlemeyi başlatır. Sunucunun açılış havuzuna dokunmaz.
- **ZFS havuz sağlığı:** okuma, havuzların durumunu, bozulan ya da hata veren diskleri ve süren eşitlemeyi de yazar.
- **ZFS aynası:** `host_disk_init` eş boyuttaki iki boş diski aynalı ZFS deposu yapar.
- **Depoyu diskiyle silme (`storage_destroy`):** hazırlanmış depoyu içindekilerle birlikte siler, diski boşaltır. İçinde makine diski ya da korumalı yedek varsa ve sistemin kullandığı depolarda çalışmaz.
- **Sunucunun diskleri (`host_disk_init`, `host_disk_wipe`):** fiziksel diskleri modeli, sağlığı ve kullanımıyla okur; boş diski ext4, LVM-thin ya da ZFS deposu yapar, kullanılmayan diski sıfırlar. Bir makinenin doğrudan kullandığı diske dokunmaz.
- **Ağ kartları (`net_add`, `net_set`, `net_delete`):** VM'e ve container'a ağ kartı ekler, kartın köprüsünü ve VLAN'ını değiştirir, bağlantısını keser, kartı siler. Kartın öbür ayarları korunur.
- **Depo yönetimi (`storage_add`, `storage_add_smb`, `storage_set`, `storage_remove`):** NFS ya da SMB paylaşımını veya sunucudaki bir klasörü depo olarak ekler, neyi tutacağını değiştirir, kapatır, kaldırır. Kaldırınca dosyalar durur; kullanılan depo kaldırılmaz. SMB parolası terminalde sorulur.
- **Kopyalama (`clone`):** kapalı VM ya da container'ın tam kopyasını açar. KeyLab'ın kurduğu konukta makine kimliği, SSH sunucu anahtarı, ağ ayarındaki MAC adresi ve ad yenilenir; sabit IP'li container'ın kopyası DHCP'ye geçer.
- **Zamanlanmış yedek (`backup_schedule`, `backup_schedule_delete`):** gün, saat, depo, konuklar ve saklanacak yedek sayısı; `backup_schedule_set` silmeden duraklatır ve sürdürür.
- **İzleme:** okuma son 24 saatin işlemci ve bellek kullanımını ve sorunlu görevlerin son satırlarını da yazar; Proxmox'un bekleyen güncellemelerini de listeler.
- **Sunucuyu güncelleme (`host_update`):** paket listesini yeniler ve bekleyen paketleri kurar. Kurulum sunucuda ayrı bir iş olarak koşar, bağlantı kopsa da sürer. Değiştirilmiş ayar dosyaları korunur ve adları yazılır; önceden gösterilmeyen bir paket kaldırılacaksa hiçbir şey kurulmaz.
- **Sunucuyu yeniden başlatma (`host_reboot`, `host_resume`):** açık konukları düzgünce kapatır, sunucuyu yeniden başlatır ve yalnız önceden açık olanları açar. Biri kapanmazsa sunucu yeniden başlatılmaz; yedek, kopyalama ya da güncelleme sürerken başlamaz.
- **Güç (`power`):** VM ya da container'ı başlatma, kapatma, yeniden başlatma, zorla durdurma.
- **Boyut (`resize`):** VM ve container'ın işlemci çekirdeğini ve belleğini değiştirme, diskini büyütme. Çalışan VM'de işlemci ve bellek yeniden başlatınca geçerli olur. KeyLab'ın kurduğu VM'de disk büyüyünce içindeki bölüm de büyür.
- **Snapshot (`snapshot`, `snapshot_rollback`, `snapshot_delete`):** VM ve container'da snapshot alma, geri dönme, silme. Çalışan konuk geri dönüşten sonra yeniden başlatılır. Geri dönme, sunucu adı yazılarak onaylanır.
- **Yedek (`backup`, `backup_restore`, `backup_overwrite`, `backup_delete`):** VM ve container yedeği alma; yedeği ayrı bir konuk olarak açma (aslı duruyorsa KeyLab'ın kurduğu VM'in kimliği ve ağ ayarındaki MAC adresi yenilenir) ya da alındığı konuğun üstüne yazma; yedek silme; `backup_protect` ile silinmeye karşı koruma. Üstüne yazma ve silme, sunucu adı yazılarak onaylanır. Numarası aynı ama başka bir makineye ait yedeği Proxmox (9.2 ve sonrası) üstüne yazdırmaz; nedeni gösterilir.
- **Yeni VM (`vm_create`, `vm_finish`):** Ubuntu Server'ı otomatik kurar. Diskte ayrı bölümler ya da küçük diskler için tek bölüm seçilir; en küçük disk sınırı yoktur.
- **Yeni container (`ct_create`):** Debian ya da Ubuntu şablonundan container açar; şablon yoksa indirir. Sudo yetkili kullanıcıyı ve yalnız anahtarla SSH'ı kurar. Adresi DHCP'den alır ya da sabit IP verilir; kullanılan adres reddedilir.
- **Silme (`delete`):** yalnız KeyLab'ın açtığı, kapalı VM ya da container'ı diskleriyle birlikte siler; sunucu adı yazılarak onaylanır.
