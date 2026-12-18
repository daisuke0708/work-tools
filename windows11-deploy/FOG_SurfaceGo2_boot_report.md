# Surface Go 2 × FOG Project：PXE 起動停止の調査と、USB(Ventoy + GRUB)経由での Capture 成功の記録

作成日: 2026-11-19
目的: 別の担当者・別の AI(Codex 等)に引き継げるよう、調査・試行・結果・未解決事項を残す。
**検証済みの事実**と**仮説(未検証)**を分けて書く。

---

## 0. 要約(3行)

1. Surface Go 2 は FOG の PXE 起動で、`init.xz...ok` の直後(画面: `EFI stub: Loaded initrd from LINUX_EFI_INITRD_MEDIA_GUID device path`)で固まる。カーネルを 3 種類替えても同じ位置で止まる。
2. 同じ bzImage / init.xz を、**Ventoy USB の GRUB(`linux` / `initrd` コマンド)から起動すると、FOS が最後まで起動し、Capture も実行できた**(検証済み)。
3. したがって、停止の原因は**カーネルの版でも Surface 本体でもなく、iPXE が bzImage を EFI アプリ(EFI stub)として起動する経路**にある可能性が高い(仮説。根拠は 5 章)。

---

## 1. 環境

| 項目 | 値 |
|---|---|
| 端末 | Microsoft Surface Go 2(128GB モデル: `/dev/nvme0n1`。64GB モデル: eMMC `/dev/mmcblk0` 約58.2GiB の画面も確認) |
| FOG | 1.5.10.2482 |
| FOG サーバー IP | 192.168.x.x(DHCP は **Kea DHCP**、同一サーバー) |
| FOG サーバー OS | 未確認 |
| iPXE | 2.0.0 (g12798) |
| FOS カーネル(当初) | 6.18.38 (`bzImage`) ※FOS 1.6.0 向けの実験的テスト版 |
| USB-LAN | Microsoft Surface USB-C to Ethernet and USB 3.0 Adapter, 型番 **1860**(MPN: JWL-00006)。Linux 側ドライバ `r8152 v1.12.13` |
| アダプタの MAC | `xx:xx:xx:xx:xx:xx`(ホストはこの MAC で識別される) |
| ブートファイル | PXE → `default.ipxe`(TFTP)→ `boot.php`(HTTP)の 2 段階 |

---

## 2. 症状

PXE 起動で FOG メニューを経由せず、以下の途中で停止:

```
DHCP 取得: OK
tftp://192.168.x.x/default.ipxe... ok
http://192.168.x.x/fog/service/ipxe/boot.php... ok
bzImage... ok
init.xz... ok
EFI stub: Loaded initrd from LINUX_EFI_INITRD_MEDIA_GUID device path
_   ← ここで停止(何分待っても進まない)
```

---

## 3. 試したこと(時系列)と結果

| # | 試行 | 結果 |
|---|---|---|
| 1 | カーネル 6.18.38(最初の状態) | 上記位置で停止 |
| 2 | 5.6.18 への変更案 → **採用せず** | FOG 公式の Kernel Update に無い。根拠は 2020 年の USB-NIC ドライバ追加の話で、6.x 系には当てはまらない |
| 3 | ホスト個別設定(Host Kernel=`bzImage_1510`, Host Init=`init_1510.xz`)。FOG **1.5.10 リリースの kernel/init ペア** | **同じ位置で停止** |
| 4 | Host Kernel Arguments に `nomodeset` | 変化なし |
| 5 | サーバー側ログ確認(`tail -f` で apache access.log、停止後に Surface からのアクセス) | アクセス無し(=カーネルが動いていないか、NIC が使えない) |
| 6 | 4.19.145(FOG 1.5.9 同梱)を Host Kernel/Init に指定 | **同じ位置で停止** |
| 7 | Kea の DHCP でこの MAC だけ `snp.efi` を返す案 | **未完了**(5.5 節参照) |
| 8 | **Ventoy USB から GRUB 経由で FOS を起動(本記録の核心)** | **起動成功**(6 章) |

**結論(検証済み)**: カーネル 3 種(6.18.38 / 1.5.10 同梱 / 4.19.145)で同一位置の停止 → 原因はカーネルの版ではない。

---

## 4. 調べたこと(外部情報)

FOG フォーラム / GitHub での既知事例。**Surface Go 2 + FOG 1.5.10 + 6.x で解決した事例は見つからなかった**。

- Surface 系(Pro 4 / Go 等)で `init.xz...ok` の後に止まる事例は多数。解決例: ファームウェア更新、別のブートファイル、ホスト個別カーネルの置き間違いの修正など。
  - 例: https://forums.fogproject.org/post/115135 , https://forums.fogproject.org/post/116216 , https://forums.fogproject.org/post/74158
- フォーラムの管理者側の見解: bzImage / init.xz のロードは iPXE が行うので、そこで止まるなら**端末と iPXE の相性**で、FOS カーネルはまだ関係しない、という指摘(https://forums.fogproject.org/post/151771)。
- GitHub FOGProject/fos **Issue #108**「Stuck at EFI stub: Loaded initrd」: `bzImage-6.18.38-fos-test` も `init.xz ... ok` の後で止まる報告(MSI/Dell 等。Surface は出てこない)。Realtek 純正ドライバが原因の一部と判断され、`r8169`(カーネル標準)への切り替えが入ったが、EFI stub の停止は「別問題」で未解決のまま。
  - https://github.com/FOGProject/fos/issues/108
- 別機種(HP)で DMA protection を無効にして直った例(https://forums.fogproject.org/post/150540)。Surface Go 2 には未適用・未確認。
- Surface 純正アダプタは、FOG のカーネルで過去にドライバ追加が必要だった(r8152 に Microsoft の ID 追加の例)。Lenovo の USB-C アダプタなら PXE で通った報告あり(https://forums.fogproject.org/post/130168)。
- FOS リリース: https://github.com/FOGProject/fos/releases(`1.5.9` = Linux 4.19.145、`1.5.10`、`1.6.0` = 6.18.59 など)。

---

## 5. 原因の仮説

### 5.1 Ventoy のソース調査で分かったこと(検証済み=ソースを読んだ)

場所: `Ventoy-master/GRUB2/MOD_SRC/grub-2.04/grub-core/loader/i386/linux.c`

- Ventoy は **GRUB 2.04 を改造**して使う(`GRUB2/buildgrub.sh`)。
- `linux` / `initrd` コマンドはこの `linux.c`。GRUB 自身が**カーネルと initrd をメモリへ読み込み**、`boot_params`(画面情報・メモリマップ含む)を自分で作り、`grub_efi_finish_boot_services()` で UEFI を終了して**カーネルの入口(`code32_start`)へ直接ジャンプ**する。**カーネルの EFI stub(LoadImage/StartImage)は経由しない**。
- ユーザー拡張: `INSTALL/grub/grub.cfg` の `ventoy_ext_menu`(約100行)。メニューで **F6** を押すと、USB のデータ領域の `/ventoy/ventoy_grub.cfg` を読み込む(`VTOY_F6_CMD`、約2539行)。

### 5.2 iPXE 側の挙動(画面から)

iPXE は bzImage を **EFI アプリとして起動**する。カーネルの EFI stub が動き、initrd は `LINUX_EFI_INITRD_MEDIA_GUID` 経由で渡される。停止位置の表示 `EFI stub: Loaded initrd ...` はこの経路そのもの。

### 5.3 仮説(**未検証**)

Surface Go 2 の UEFI と、**EFI stub 経由の起動(iPXE 方式)**が相性が悪く、stub 実行直後にカーネルが進めない。GRUB の旧来の受け渡し(5.1)では通る。
- 裏付け: 同じ kernel/init が GRUB 経由では起動した(6 章)。カーネル 3 種でも同じ位置で停止した(3 章)。
- 未検証: 停止の具体的な内部原因(stub 内のどこか、画面初期化か、メモリ割り当てか)は不明。
- 注意: GRUB の新しい版は `linux` の挙動が異なる場合がある(2.04 は上記のとおり。他版は未確認)。

### 5.4 USB-LAN について(補足)

- 初回の USB 起動で `No link detected on enp0s20f0u1u1`(ケーブル未接続の可能性あり)。
- 2 回目: DHCP を通過して `Fatal Error: Unknown request type :: Null`(`type=` 未指定のため。ネットワークは通っていた)。
- 3 回目: `No network interfaces found (verifyNetworkConnection)`(USB-LAN の認識が遅れた可能性)。
- 4 回目: カーネル引数に **`has_usb_nic=1` を追加**して Capture が通った。
- **`has_usb_nic=1` が効いたのか、ケーブルの挿し直しだけで直ったのかは分離できていない**。ただし USB-NIC 認識待ちの引数なので、残して使うのが無難。
- ログに `r8152 ... Direct firmware load for rtl_nic/rtl8153b-2.fw failed with error -2`(PHY 補助ファームウェアが initrd に無い)。Capture は通ったので致命的ではない。

### 5.5 未完了の試行(Kea)

- 目的: この MAC だけ `snp.efi` を返す。
- Kea 設定ファイル `/etc/kea/` は **root のみ閲覧可**(`sudo ls` で見える)。`sudo kea-dhcp4 -t` はパス違いで失敗(`/etc/kea/kea-dhcp.conf` と打っていた。その後 `4` を入れても同じエラーと報告があり、**実在するファイル名は未確認のまま**)。
- 設計上の落とし穴: MAC 固定の予約でブートファイルを替えると、**iPXE の 2 段階目(`default.ipxe`)にも同じファイルが返り、無限ループになる**。クラスで `not substring(option[77].hex,0,4) == 'iPXE'` を条件にして 1 段階目だけに適用する必要がある。
  ```
  {
    "name": "surfacego2_stage1",
    "test": "pkt4.mac == 0xXXXXXXXXXXXX and not substring(option[77].hex,0,4) == 'iPXE'",
    "boot-file-name": "snp.efi",
    "option-data": [ { "name": "boot-file-name", "data": "snp.efi" } ]
  }
  ```
  `client-classes` の先頭に置く想定(**既存の FOG 用クラスより優先されるかは、実際の設定を見て要確認**)。**未適用・未検証**。
- 設定変更前に必ずバックアップ(`kea-dhcp4.conf.bak`)と、`kea-dhcp4 -t` の構文チェックを行うこと。

---

## 6. 成功した手順(検証済み)

### 6.1 準備

FOG サーバー(`/var/www/fog/service/ipxe/`)に、FOG 公式のリリースから取得(ファイルの存在は HTTP 302 で確認済み):

```
sudo wget -O bzImage_1510 https://github.com/FOGProject/fos/releases/download/1.5.10/bzImage
sudo wget -O init_1510.xz https://github.com/FOGProject/fos/releases/download/1.5.10/init.xz
```
(4.19.145 は `.../releases/download/1.5.9/bzImage` と `init.xz`)

Ventoy USB のデータ領域に `fos` フォルダを作り、`bzImage` と `init.xz`(名前から `_1510` を除く)を置く。

### 6.2 `/ventoy/ventoy_grub.cfg`(動作した最終形)

**注意**: `${vt_plugin_path}` を使うと `disk 'hd0,2' not found` になったので、`search` でファイルの場所を探す方式にした。`linux` の行は**1行**で書く。

```
menuentry "FOS test" {
  search --no-floppy --file --set=fosroot /fos/bzImage
  linux ($fosroot)/fos/bzImage loglevel=7 root=/dev/ram0 rw ramdisk_size=275000 consoleblank=0 isdebug=yes has_usb_nic=1
  initrd ($fosroot)/fos/init.xz
}
menuentry "FOG Capture" {
  search --no-floppy --file --set=fosroot /fos/bzImage
  linux ($fosroot)/fos/bzImage loglevel=4 root=/dev/ram0 rw ramdisk_size=275000 keymap=0 web=http://192.168.x.x/fog/ consoleblank=0 rootfstype=ext4 nvme_core.default_ps_max_latency_us=0 setmacto=xx:xx:xx:xx:xx:xx mac=xx:xx:xx:xx:xx:xx ftp=192.168.x.x storage=192.168.x.x:/images/dev/ storageip=192.168.x.x osid=9 irqpoll hostname=Sarfacego2_01 chkdsk=0 img=SurfaceGo2-i3-8gen-128gb imgType=n imgPartitionType=all imgid=7 imgFormat=5 PIGZ_COMP=-6 hostearly=1 pct=7 ignorepg=1 type=up has_usb_nic=1
  initrd ($fosroot)/fos/init.xz
}
```

### 6.3 引数の作り方(FOG の `boot.php` から変換)

1. FOG Web で、対象ホストに **Capture** タスクを登録(Debug のチェックは外す)。
2. ブラウザで `http://192.168.x.x/fog/service/ipxe/boot.php?mac=<MAC>` を開くと、iPXE スクリプトが返る。
3. `kernel bzImage ...` の行を GRUB の `linux` 行に変換:
   - 先頭の `kernel bzImage` → `linux ($fosroot)/fos/bzImage`
   - `initrd=init.xz` を**削除**(GRUB では `initrd` コマンドで渡す)
   - **`setmacto=${setmacto}` は iPXE 変数のため、実際の MAC に置換**(GRUB では空になる)
   - 末尾に `has_usb_nic=1` を追加
   - `type=up` が Capture、`type=down` が Deploy

### 6.4 起動操作

1. LAN ケーブルを USB-LAN アダプタと LAN ポートの両方に挿す。
2. Surface を Ventoy USB で起動(音量ダウン + 電源)。
3. Ventoy メニューで **F6** → `FOG Capture`。

### 6.5 結果(画面で確認)

- FOS 起動 → `Init Version: 20230305` のバナー(FOG debug mode / 通常 Capture 両方確認)
- ネットワーク: r8152 が `enp0s20f0u1u1` として認識、DHCP 成功(最終回)
- Capture 実行: パーティション情報保存 → ページファイル/休止ファイル削除 → 縮小 → partclone(青い進捗画面)まで到達
- 縮小後の最小サイズ: `Possible resize partition size: 28278829k`(約27GB)
- 画面上の `The protective MBR's 0xEE partition is oversized! Auto-repairing.` は gdisk の通常表示

---

## 7. 重要な注意(運用上)

- **Capture(サイズ変更可能イメージ `imgType=n`)は、元の Surface のディスクに手を加える**。Windows のパーティションを一時的に縮め、ページファイルと休止ファイルを削除し、完了後に元の大きさに戻す。データは消えないが、**途中で電源断・USB/LAN 抜けを起こすと Windows が起動しなくなる恐れ**がある。充電ケーブルを挿しておく。(なお、この説明を当初の回答で省略してしまい、後から訂正した。)
- **Capture は既存イメージを上書きする**(同名イメージが既にある場合)。イメージ名 `SurfaceGo2-i3-8gen-128gb` に既存の大事なデータがないか確認すること。
- **FOG のホストは MAC で識別される**。同じ USB-LAN アダプタを複数の Surface に使い回すと、すべて同じホスト扱いになる(タスクとイメージを都度切り替える運用になる。ホスト名も同じになる)。
- **Deploy は対象ディスク全体を上書きする**。

---

## 8. 128GB で作ったイメージを 64GB(eMMC)に展開できるか

- 縮小後の Windows パーティションは約27GB(画面より)。64GB モデルのディスクは約58.2GiB。**入る見込みは高い**(未検証。容量不足なら Deploy 開始時にエラーになる)。
- 128GB は `/dev/nvme0n1`、64GB は `/dev/mmcblk0`。**FOG のホスト設定の `Host Primary Disk` は空欄**にして自動判定させる。
- Windows は CPU 違い(Core i3 / Pentium)でも通常ドライバを調整するが、**未検証**。複数台展開なら sysprep での一般化が無難。
- Deploy 用には、Deploy タスクを登録して `boot.php` の引数を取得し、`type=down` の `FOG Deploy` エントリを作る。

---

## 9. 今後: FOG の PXE から直接起動できるようにするには(アイデア)

**PXE 経由で FOG メニュー → 起動、を実現するには、iPXE の EFI stub 経由を回避して、GRUB 方式の受け渡しにする必要がある**(仮説 5.3 が正しい場合)。

### 案 A: GRUB をネットワークブートで使う(Surface の MAC だけ)

- DHCP(Kea)で、この MAC には `grubnetx64.efi` 相当(自前ビルドの GRUB EFI)を返す。
- GRUB は TFTP/HTTP で `bzImage` と `init.xz` を取得し、`linux` / `initrd` で起動する。
- 前提: GRUB のバージョンを確認する。**Ventoy の GRUB 2.04 と同じ旧式の `linux` ローダー**になるビルドを使うこと(`grub-mkimage` で `linux`, `efinet`, `tftp`, `http`, `normal`, `configfile` などを含める。新しい版は挙動が異なる可能性)。
- Kea の iPXE ループ回避(5.5)が必要。
- **未検証**。

### 案 B: iPXE から GRUB に `chain`

- 通常の FOG メニュー(iPXE)で選択後、`chain grubx64.efi` で GRUB に渡す。Surface だけ通常メニューと別経路にできる。
- GRUB が、ネットワークに依存しない場合は難しいので、案 A と同様の GRUB ビルドが必要。**未検証**。

### 案 C: `boot.php` の出力から GRUB の設定を自動生成するスクリプト

- 実運用では、タスクごとに引数が変わる(`type=up/down`、`img`、`imgid` など)ため、手書きは現実的でない。
- 例: GRUB 側から取得するのではなく、サーバー上で `boot.php?mac=...` を取得し、6.3 の変換規則(`initrd=` 削除、`${setmacto}` 置換、`kernel`→`linux`)を適用して、MAC ごとの `grub.cfg`(`/tftpboot/grub/` など)を出力する。
- **未実装**。

### 案 D: 当面の運用(実績あり)

- Ventoy USB + `ventoy_grub.cfg` に `FOG Capture` / `FOG Deploy` のエントリを作る(6 章)。端末ごとの PXE の問題を回避でき、USB の差し替えだけで運用できる。

### 案 E: 上流への報告

- FOG のフォーラム / `FOGProject/fos` の Issue #108 に、Surface Go 2 + iPXE 2.0.0 (g12798) + EFI stub での停止、**GRUB 2.04 経由なら起動する**という検証結果を共有する。再現条件の整理に有用。

### 他に確認する価値があるもの

- Surface の UEFI ファームウェアを最新にする。
- DHCP でこの MAC に `snp.efi` / `snponly.efi` を返して再試験(5.5)。USB から `snp.efi` を `EFI/BOOT/BOOTX64.EFI` として起動する方法なら、Kea を触らずに試せる。
- DMA protection などの UEFI 設定(Surface UEFI で該当設定が見える場合のみ)。
- USB-LAN は、Surface 純正以外(Lenovo、Realtek / ASIX 系)でも試す。(今回はスキップした。)

---

## 10. 未解決・未確認の一覧

| 項目 | 状態 |
|---|---|
| 停止の内部原因(EFI stub のどこで止まるか) | 不明。仮説のみ |
| Kea の設定ファイル名 / 構文チェックの失敗理由 | 未解決(`ls -l /etc/kea/`、`ps aux \| grep [k]ea-dhcp4`、`systemctl cat kea-dhcp4-server` の出力待ち) |
| `snp.efi` への切り替え効果 | 未検証 |
| Surface UEFI ファームウェア更新の効果 | 未検証 |
| `has_usb_nic=1` の効果の切り分け | 未分離 |
| `rtl8153b-2.fw` 欠落の影響 | 今回は Capture 成功、影響は不明 |
| Capture 完了後の動作(Windows の正常起動、FOG のイメージサイズ) | 結果待ち |
| 64GB モデルへの Deploy | 未検証 |
| FOG サーバー OS / バージョン、Kernel Update メニューの内容 | 未確認 |

---

## 11. 主なファイル / パス

- FOG サーバー: `/var/www/fog/service/ipxe/`(環境により `/var/www/html/fog/service/ipxe/`)
- Kea: `/etc/kea/`(root のみ閲覧可)、サービス名 `kea-dhcp4-server`(Debian/Ubuntu)または `kea-dhcp4`(RHEL 系)
- Ventoy ソース(手元): `C:\Users\user\claude_code\Ventoy-master\`
  - `GRUB2/MOD_SRC/grub-2.04/grub-core/loader/i386/linux.c`
  - `INSTALL/grub/grub.cfg`(`ventoy_ext_menu` 約100行、F6 約2539行)
- Ventoy USB: `/fos/bzImage`、`/fos/init.xz`、`/ventoy/ventoy_grub.cfg`