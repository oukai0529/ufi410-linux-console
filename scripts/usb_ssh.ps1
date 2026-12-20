# Quick passwordless SSH into UFI103S-410 over USB RNDIS (192.168.69.1)
param(
    [string]$Cmd = ""
)
$key = Join-Path $PSScriptRoot '..\build\keys\ufi_ed25519'
if ($Cmd) {
    ssh -i $key -o StrictHostKeyChecking=accept-new root@192.168.69.1 $Cmd
} else {
    ssh -i $key -o StrictHostKeyChecking=accept-new root@192.168.69.1
}
