# A software video card for tests: Vulkan of Mesa (lavapipe). It is registered the way a real driver does it, because the
# loader of Vulkan ignores VK_DRIVER_FILES when a program runs as the administrator, and on the build machine all do.
param([string]$Sdk = "1.4.357.0")
$ErrorActionPreference = "Stop"
$loader = "C:\Windows\System32\vulkan-1.dll"
if (-not (Test-Path $loader)) {
    if (-not (Test-Path "C:\VulkanSDK\$Sdk")) {
        curl.exe -sSfL -o sdk.exe "https://sdk.lunarg.com/sdk/download/$Sdk/windows/vulkansdk-windows-X64-$Sdk.exe"
        $signed = Get-AuthenticodeSignature sdk.exe
        if ($signed.Status -ne "Valid" -or $signed.SignerCertificate.Subject -notmatch "LunarG") { throw "Not signed by LunarG" }
        Start-Process .\sdk.exe "--accept-licenses --default-answer --confirm-command install" -Wait
    }
    if (-not (Test-Path $loader)) {
        $found = Get-ChildItem -Recurse "C:\VulkanSDK\$Sdk" -Filter vulkan-1.dll | Select-Object -First 1
        "Loader: $($found.FullName)"
        Copy-Item $found.FullName $loader
    }
}
curl.exe -sSfL -o mesa.7z https://github.com/pal1000/mesa-dist-win/releases/download/25.2.8/mesa3d-25.2.8-release-msvc.7z
7z x -y -omesa mesa.7z | Out-Null
$driver = (Get-ChildItem -Recurse mesa -Filter "lvp_icd*.json" | ? FullName -match "x64" | Select-Object -First 1).FullName
"Driver: $driver"
New-Item -Force "HKLM:\SOFTWARE\Khronos\Vulkan\Drivers" | Out-Null
New-ItemProperty -Force "HKLM:\SOFTWARE\Khronos\Vulkan\Drivers" -Name $driver -Value 0 -PropertyType DWord | Out-Null
