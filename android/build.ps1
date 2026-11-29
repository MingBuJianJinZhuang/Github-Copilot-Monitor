param(
    [Parameter(Mandatory)] [string]$Jdk,
    [Parameter(Mandatory)] [string]$AndroidJar,
    [Parameter(Mandatory)] [string]$BuildTools,
    [Parameter(Mandatory)] [string]$WorkDirectory,
    [Parameter(Mandatory)] [string]$OutputApk
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:JAVA_HOME = (Resolve-Path -LiteralPath $Jdk).Path
$AndroidJar = (Resolve-Path -LiteralPath $AndroidJar).Path
$BuildTools = (Resolve-Path -LiteralPath $BuildTools).Path

if (Test-Path -LiteralPath $WorkDirectory) {
    throw 'Choose a new build directory.'
}
$work = (New-Item -ItemType Directory -Path $WorkDirectory).FullName
$classes = (New-Item -ItemType Directory -Path (Join-Path $work 'classes')).FullName
$tests = (New-Item -ItemType Directory -Path (Join-Path $work 'tests')).FullName
$dex = (New-Item -ItemType Directory -Path (Join-Path $work 'dex')).FullName
$resources = Join-Path $work 'resources.zip'
$unaligned = Join-Path $work 'unaligned.apk'
$aligned = Join-Path $work 'aligned.apk'

& (Join-Path $BuildTools 'aapt2.exe') compile --dir (Join-Path $PSScriptRoot 'res') -o $resources
& (Join-Path $BuildTools 'aapt2.exe') link -I $AndroidJar --manifest (Join-Path $PSScriptRoot 'AndroidManifest.xml') -A (Join-Path $PSScriptRoot 'assets') -o $unaligned $resources
$sourceFiles = @(Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'src') -Filter '*.java' | Select-Object -ExpandProperty FullName)
& (Join-Path $Jdk 'bin/javac.exe') --release 8 -encoding UTF-8 -cp $AndroidJar -d $classes @sourceFiles
& (Join-Path $Jdk 'bin/javac.exe') --release 8 -encoding UTF-8 -cp "$AndroidJar;$classes" -d $tests (Join-Path $PSScriptRoot 'tests/OriginTest.java')
& (Join-Path $Jdk 'bin/java.exe') -cp "$AndroidJar;$classes;$tests" io.github.mingbujianjinzhuang.copilotmonitor.OriginTest
$classJar = Join-Path $work 'classes.jar'
& (Join-Path $Jdk 'bin/jar.exe') cf $classJar -C $classes .
& (Join-Path $BuildTools 'd8.bat') --release --min-api 26 --lib $AndroidJar --output $dex $classJar
& (Join-Path $Jdk 'bin/jar.exe') uf $unaligned -C $dex classes.dex
& (Join-Path $BuildTools 'zipalign.exe') -f 4 $unaligned $aligned

$signing = Join-Path $PSScriptRoot '.signing'
if (!(Test-Path -LiteralPath $signing)) {
    New-Item -ItemType Directory -Path $signing | Out-Null
}
$keystore = Join-Path $signing 'release.p12'
$credentialFile = Join-Path $signing 'release-password.xml'
$hasKey = Test-Path -LiteralPath $keystore
$hasPassword = Test-Path -LiteralPath $credentialFile
if ($hasKey -ne $hasPassword) {
    throw 'The release key and its protected password must both be present.'
}
if ($hasPassword) {
    $credential = Import-Clixml -LiteralPath $credentialFile
} else {
    $password = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    $credential = [pscredential]::new('copilot-monitor', (ConvertTo-SecureString $password -AsPlainText -Force))
}

try {
    $env:COPILOT_APK_SIGN_PASSWORD = $credential.GetNetworkCredential().Password
    if (!$hasKey) {
        & (Join-Path $Jdk 'bin/keytool.exe') -genkeypair -storetype PKCS12 -keystore $keystore -storepass:env COPILOT_APK_SIGN_PASSWORD -alias copilot-monitor -keyalg RSA -keysize 3072 -validity 10000 -dname 'CN=Copilot Monitor Android'
        $credential | Export-Clixml -LiteralPath $credentialFile
    }
    & (Join-Path $BuildTools 'apksigner.bat') sign --v4-signing-enabled false --ks $keystore --ks-key-alias copilot-monitor --ks-pass env:COPILOT_APK_SIGN_PASSWORD --out $OutputApk $aligned
} finally {
    Remove-Item Env:COPILOT_APK_SIGN_PASSWORD -ErrorAction SilentlyContinue
}

& (Join-Path $BuildTools 'apksigner.bat') verify --verbose $OutputApk
& (Join-Path $BuildTools 'zipalign.exe') -c 4 $OutputApk
& (Join-Path $BuildTools 'aapt2.exe') dump badging $OutputApk
