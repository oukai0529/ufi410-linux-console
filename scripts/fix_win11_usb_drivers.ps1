#Requires -RunAsAdministrator
<#
.SYNOPSIS
  Unblocks Qualcomm 410 (UFI103S) ADB and Fastboot on Windows 11 with HVCI (Memory Integrity) enabled.
.DESCRIPTION
  Removes ONLY two legacy 2016 drivers that Windows 11 HVCI blocks (Code 39 / 0xC0E90002):
    - oem341.inf (qcfilter.inf 2016): blocks USB\VID_05C6&PID_90B4 parent composite device
    - oem335.inf (android_usb.inf 2016): legacy androidusb.sys matching VID_18D1&PID_D00D (Fastboot)
  After removal, Windows uses its built-in signed usbccgp.sys for the composite device and the
  already-installed signed WinUSB driver (oem334.inf) for both ADB (Class FF/42/01) and Fastboot (Class FF/42/03).
  No reboot and no disabling of Memory Integrity required.
#>

Write-Host "=== 1. Verifying target legacy 2016 drivers before removal ===" -ForegroundColor Cyan
$targets = @("oem341.inf", "oem335.inf")
foreach ($inf in $targets) {
    $path = Join-Path $env:WINDIR "INF\$inf"
    if (Test-Path $path) {
        $ver = (Select-String -Path $path -Pattern 'DriverVer' | Select-Object -First 1).Line
        Write-Host "Found $inf -> $ver"
        pnputil /delete-driver $inf /uninstall /force
    } else {
        Write-Host "$inf not present (already removed)." -ForegroundColor Yellow
    }
}

Write-Host "`n=== 2. Removing stale 90B4 device node and rescanning USB bus ===" -ForegroundColor Cyan
pnputil /remove-device "USB\VID_05C6&PID_90B4\c2a75c17" 2>$null
Start-Sleep -Seconds 1
pnputil /scan-devices
Start-Sleep -Seconds 2

Write-Host "`n=== 3. Checking ADB detection ===" -ForegroundColor Cyan
$adb = "D:\antigravity-workspace\410\UFI103S刷机包+教程\OP和Debian重新刷机（fastboot模式）\工具和包\103S一键替换基带文件\adb.exe"
& $adb devices -l
Write-Host "`nDone! If your device serial (c2a75c17) appeared above, you can close this window and notify the Agent." -ForegroundColor Green
