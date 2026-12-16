# ============================================================
#  fix-laptop-black-screen.ps1
#  Sửa lỗi laptop tự tắt màn hình / đơ màn hình đen (Windows 10/11)
#  Cách chạy: chuột phải PowerShell -> Run as Administrator, rồi:
#     Set-ExecutionPolicy -Scope Process Bypass -Force
#     .\fix-laptop-black-screen.ps1
# ============================================================

$ErrorActionPreference = 'Continue'

# --- Cần quyền Admin ---
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "Hay chay script bang quyen Administrator!" -ForegroundColor Red
    exit 1
}

$desktop = [Environment]::GetFolderPath('Desktop')
$log     = Join-Path $desktop "laptop-fix-report.txt"
Start-Transcript -Path $log -Force | Out-Null

function Step($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }

# ------------------------------------------------------------
Step "0. Tao diem khoi phuc (de hoan tac neu can)"
try {
    Enable-ComputerRestore -Drive "$env:SystemDrive\" -ErrorAction SilentlyContinue
    Checkpoint-Computer -Description "Truoc khi sua man hinh den" -RestorePointType MODIFY_SETTINGS -ErrorAction Stop
    Write-Host "Da tao restore point."
} catch { Write-Host "Khong tao duoc restore point (co the da tao trong 24h qua): $($_.Exception.Message)" -ForegroundColor Yellow }

# ------------------------------------------------------------
Step "1. CHAN DOAN - cac su kien loi gan day"
Write-Host "-- Tat may dot ngot / crash (Kernel-Power 41, BugCheck 1001, Event 6008) --"
Get-WinEvent -FilterHashtable @{LogName='System'; Id=41,1001,6008; StartTime=(Get-Date).AddDays(-14)} -ErrorAction SilentlyContinue |
    Select-Object -First 10 TimeCreated, Id, ProviderName, @{n='Msg';e={($_.Message -split "`n")[0]}} | Format-Table -AutoSize -Wrap

Write-Host "-- Driver card man hinh bi dung/reset (Display 4101) --"
Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Display'; StartTime=(Get-Date).AddDays(-14)} -ErrorAction SilentlyContinue |
    Select-Object -First 10 TimeCreated, Id, @{n='Msg';e={($_.Message -split "`n")[0]}} | Format-Table -AutoSize -Wrap

Write-Host "-- Loi o cung / disk (Event 7, 11, 51, 153) --"
Get-WinEvent -FilterHashtable @{LogName='System'; Id=7,11,51,153; StartTime=(Get-Date).AddDays(-14)} -ErrorAction SilentlyContinue |
    Select-Object -First 10 TimeCreated, Id, ProviderName, @{n='Msg';e={($_.Message -split "`n")[0]}} | Format-Table -AutoSize -Wrap

Write-Host "-- Card man hinh & driver --"
Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, DriverDate, Status | Format-List

Write-Host "-- Suc khoe o cung --"
Get-PhysicalDisk -ErrorAction SilentlyContinue | Select-Object FriendlyName, MediaType, HealthStatus, OperationalStatus | Format-Table -AutoSize

Write-Host "-- Nhiet do (neu may ho tro) --"
try {
    Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop |
        ForEach-Object { "{0}: {1:N1} C" -f $_.InstanceName, (($_.CurrentTemperature/10) - 273.15) }
} catch { Write-Host "May khong cho doc nhiet do qua WMI (dung HWiNFO de xem)." }

# ------------------------------------------------------------
Step "2. Tat Fast Startup (nguyen nhan pho bien gay den man hinh / treo khi bat may)"
powercfg /h off 2>$null
Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' -Name HiberbootEnabled -Value 0 -ErrorAction SilentlyContinue
Write-Host "Da tat Fast Startup + Hibernate."

# ------------------------------------------------------------
Step "3. Cau hinh nguon dien: tranh ngu/tat man hinh/ngat thiet bi bat ngo"
# Dung scheme dang dung
$scheme = (powercfg /getactivescheme) -replace '.*GUID:\s*([a-f0-9\-]+).*','$1'

# Man hinh tat sau 15 phut khi cam dien, 10 phut khi dung pin; khong tu sleep khi cam dien
powercfg /change monitor-timeout-ac 15
powercfg /change monitor-timeout-dc 10
powercfg /change standby-timeout-ac 0
powercfg /change standby-timeout-dc 30
powercfg /change disk-timeout-ac 0

# PCI Express Link State Power Management = Off (gay den man hinh voi nhieu laptop)
powercfg /setacvalueindex $scheme SUB_PCIEXPRESS ASPM 0
powercfg /setdcvalueindex $scheme SUB_PCIEXPRESS ASPM 0
# USB selective suspend = Disabled
powercfg /setacvalueindex $scheme 2a737441-1930-4402-8d77-b2bebba308a3 48e6b7a6-50f5-4782-a5d4-53bb8f07e226 0
powercfg /setdcvalueindex $scheme 2a737441-1930-4402-8d77-b2bebba308a3 48e6b7a6-50f5-4782-a5d4-53bb8f07e226 0
# Hybrid sleep off
powercfg /setacvalueindex $scheme SUB_SLEEP HYBRIDSLEEP 0
powercfg /setdcvalueindex $scheme SUB_SLEEP HYBRIDSLEEP 0
# Dong may: khong lam gi khi gap nap (khi cam dien) - tranh man hinh den kho hieu
powercfg /setacvalueindex $scheme SUB_BUTTONS LIDACTION 0
powercfg /setactive $scheme
Write-Host "Da cap nhat power plan."

# ------------------------------------------------------------
Step "4. Chong 'man hinh den roi treo' do driver do hoa"
# TDR: cho GPU nhieu thoi gian phuc hoi hon (mac dinh 2s -> 10s)
$gfx = 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers'
Set-ItemProperty -Path $gfx -Name TdrDelay   -Type DWord -Value 10 -ErrorAction SilentlyContinue
Set-ItemProperty -Path $gfx -Name TdrDdiDelay -Type DWord -Value 10 -ErrorAction SilentlyContinue
# Tat Multiplane Overlay (MPO) - nguyen nhan da biet gay nhap nhay/den man hinh
$dwm = 'HKLM:\SOFTWARE\Microsoft\Windows\Dwm'
if (-not (Test-Path $dwm)) { New-Item $dwm -Force | Out-Null }
Set-ItemProperty -Path $dwm -Name OverlayTestMode -Type DWord -Value 5
# Tat Panel Self Refresh cua Intel (neu co) - hay gay den man hinh
$intel = 'HKLM:\SOFTWARE\Intel\KMD'
if (Test-Path $intel) { Write-Host "(Intel GPU: nen tat Panel Self Refresh trong Intel Graphics Command Center neu van loi)" }
Write-Host "Da dat TDR=10s va tat MPO."

# ------------------------------------------------------------
Step "5. Sua file he thong (SFC + DISM) - mat vai phut"
DISM /Online /Cleanup-Image /RestoreHealth
sfc /scannow

# ------------------------------------------------------------
Step "6. Kiem tra o dia (chi quet, khong khoi dong lai)"
chkdsk $env:SystemDrive /scan

# ------------------------------------------------------------
Step "7. Tao bao cao pin & nang luong"
powercfg /batteryreport /output "$desktop\battery-report.html" | Out-Null
powercfg /energy /duration 20 /output "$desktop\energy-report.html" | Out-Null
Write-Host "Da luu battery-report.html va energy-report.html tren Desktop."

# ------------------------------------------------------------
Step "8. Kiem tra Windows Update / driver"
Write-Host "Driver card man hinh nen cap nhat TRUC TIEP tu NVIDIA / AMD / Intel hoac trang hang laptop."
Write-Host "Neu loi bat dau sau 1 lan cap nhat driver: Device Manager > Display adapters > Properties > Roll Back Driver."

Stop-Transcript | Out-Null

Write-Host "`n============================================" -ForegroundColor Green
Write-Host " XONG. Bao cao: $log" -ForegroundColor Green
Write-Host " HAY KHOI DONG LAI MAY de ap dung toan bo thay doi." -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host @"

Neu van bi, kha nang cao la PHAN CUNG - kiem tra:
  * Nhiet do qua cao -> ve sinh quat, thay keo tan nhiet (dung HWiNFO64 de xem)
  * Pin phong / sac loi -> thu thao pin, chay bang sac truc tiep
  * RAM loi -> chay 'mdsched.exe' (Windows Memory Diagnostic)
  * O cung/SSD sap hong -> xem HealthStatus o tren, dung CrystalDiskInfo
  * Cap man hinh / man hinh loi -> noi man hinh ngoai, neu man ngoai van sang thi do la man hinh/cap
Meo nhanh khi man hinh den: bam  Win + Ctrl + Shift + B  de reset driver do hoa.
"@

# --- Hoan tac (neu can) ---
# powercfg /h on
# Remove-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\Dwm' -Name OverlayTestMode
# Remove-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers' -Name TdrDelay,TdrDdiDelay
# Hoac dung System Restore de quay ve diem khoi phuc o buoc 0.
