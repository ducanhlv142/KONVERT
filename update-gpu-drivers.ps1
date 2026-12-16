# ============================================================
#  update-gpu-drivers.ps1
#  Cap nhat driver (card AMD/Intel/NVIDIA, chipset...) qua Windows Update
#  Chay bang PowerShell quyen Administrator:
#     Set-ExecutionPolicy -Scope Process Bypass -Force
#     .\update-gpu-drivers.ps1
# ============================================================

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Write-Host "Hay chay bang quyen Administrator!" -ForegroundColor Red; exit 1 }

function Step($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }

Step "1. Driver man hinh hien tai"
Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, DriverDate | Format-Table -AutoSize

Step "2. Tao diem khoi phuc"
try {
    Enable-ComputerRestore -Drive "$env:SystemDrive\" -ErrorAction SilentlyContinue
    Checkpoint-Computer -Description "Truoc khi cap nhat driver" -RestorePointType MODIFY_SETTINGS -ErrorAction Stop
    Write-Host "OK"
} catch { Write-Host "Bo qua (co the da co restore point trong 24h): $($_.Exception.Message)" -ForegroundColor Yellow }

Step "3. Cai module PSWindowsUpdate (tu PowerShell Gallery)"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    if (-not (Get-PackageProvider -Name NuGet -ErrorAction SilentlyContinue)) {
        Install-PackageProvider -Name NuGet -MinimumVersion 2.8.5.201 -Force | Out-Null
    }
    if (-not (Get-Module -ListAvailable -Name PSWindowsUpdate)) {
        Install-Module -Name PSWindowsUpdate -Force -Scope CurrentUser -AllowClobber
    }
    Import-Module PSWindowsUpdate -ErrorAction Stop
} catch {
    Write-Host "Khong cai duoc PSWindowsUpdate: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Thu thu cong: Settings > Windows Update > Advanced options > Optional updates > Driver updates." -ForegroundColor Yellow
    exit 1
}

Step "4. Tim driver moi tren Windows Update"
$drivers = Get-WindowsUpdate -MicrosoftUpdate -Category 'Drivers' -ErrorAction SilentlyContinue
if (-not $drivers) {
    Write-Host "Windows Update khong co driver moi nao." -ForegroundColor Yellow
} else {
    $drivers | Select-Object KB, Title, Size | Format-Table -AutoSize -Wrap
    $ans = Read-Host "Cai tat ca driver o tren? (y/n)"
    if ($ans -eq 'y') {
        Install-WindowsUpdate -MicrosoftUpdate -Category 'Drivers' -AcceptAll -IgnoreReboot
    }
}

Step "5. Neu driver AMD van cu: lay tu trang hang"
Write-Host @"
Windows Update co the khong co ban AMD moi nhat. Khi do:
  1. Vao trang ho tro cua hang laptop (HP: support.hp.com > nhap ma may > Drivers)
     va tai: Chipset + AMD Graphics. Day la ban an toan nhat cho laptop.
  2. Hoac dung AMD Auto-Detect tool tai amd.com/support (tu nhan dien card).
"@
$open = Read-Host "Mo trang ho tro AMD trong trinh duyet? (y/n)"
if ($open -eq 'y') { Start-Process "https://www.amd.com/en/support/download/drivers.html" }

Write-Host "`nXONG. Khoi dong lai may, roi kiem tra lai driver bang lenh:" -ForegroundColor Green
Write-Host "  Get-CimInstance Win32_VideoController | Select Name, DriverVersion, DriverDate"
