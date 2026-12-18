# 第1段階 20台監視

## 目的
- Server A / B のFOG APIからHost・Task・Multicast状態を読み取り、対象PCを一覧表示します。
- 第1段階は監視専用です。Image割当やDeploy taskの発行は行いません。
- Windows側のPnPUtil結果を監視画面へ送信し、問題デバイスの有無を見える化します。

## 1GbE運用時
オンボード1GbEを展開LANに使用し、Server A/Bを物理分離している間は、1つの監視プロセスから両Serverへ同時到達できない場合があります。その場合はセルA/Bを個別確認します。共通管理経路を確保した後に20台統合表示を行います。

## Linux側導入
1. `monitor.env.example` を `/etc/osdeploy/monitor.env` へコピーします。
2. FOG URL / API Token / User Token / `POSTCHECK_TOKEN` / `MONITOR_HOSTS` / `WEB_BIND` を実値へ変更します。
3. `sudo bash install.sh` を実行します。installerは設定検証に合格した場合だけサービスをenable/restartします。未設定・プレースホルダー・不正な公開条件ではdisabled/stoppedのまま終了します。
4. `systemctl status osdeploy-monitor --no-pager` で起動を確認します。
5. Linuxローカルhealth、セル内Windowsからのhealth、正Token成功、誤Token拒否を確認します。
6. 管理LAN成立後にServer Aを中央集約へ切り替える場合は、環境構築手順書のFirewall限定公開を先に成立させます。`WEB_BIND=0.0.0.0` はその確認後だけ使用します。

## Windows側PnP結果送信
第1段階だけで本番運用する場合は、管理者PowerShellで `install_postcheck_task.ps1` を実行し、起動後にPnP状態を自動送信できます。

```powershell
.\install_postcheck_task.ps1 -ScriptPath .\postdeploy_pnp_check.ps1 -Token '<POSTCHECK_TOKEN>'
```

Windowsコンピューター名とFOG Host名が一致しない場合に備え、送信時にSerial/MACも記録します。監視側はFOG Host ID、FOG Host名、Serial、MACを使って結果を照合します。

## 第2段階へ進んだ場合
第2段階では、単なるPnP確認タスクを「承認済みINFの自動補完＋再判定」タスクへ置き換えます。第2段階の `install_driver_remediation_task.ps1` を実行すると、第1段階の `OSDeploy-PnPPostCheck` タスクは停止・置換されます。

## 注意
- Host名の初期監視対象は `PC01`～`PC20` です。FOG Host名が異なる場合は `MONITOR_HOSTS` を変更してください。
- 実FOG API応答とInventory項目はPoCで必ず確認してください。
- PnP結果はソフトウェア上のデバイス状態です。外観・液晶・キーボード等の物理検査は人が行います。


## 手動PnP結果の権限
手動OK/NGはブラウザーへ `POSTCHECK_TOKEN` を埋めず、リバースプロキシ認証済みの `MANUAL_RESULT_GROUP`（既定 `osdeploy-operators`）所属者だけが `/api/manual-postcheck` を実行できます。Windows自動送信は別の `POSTCHECK_TOKEN` を使用します。
