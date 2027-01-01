[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv-build\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        python -m venv .venv-build
        if ($LASTEXITCODE -ne 0) { throw 'Instala Python 3.14 x64 para compilar.' }
    }
    if (-not (Test-Path -LiteralPath 'build\tools\ffmpeg.exe')) {
        throw 'Copia el artefacto tools-Windows-x64 a build\tools.'
    }
    & $python -m pip install --disable-pip-version-check -r requirements.txt 'pyinstaller==6.22.3'
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias de compilación.' }

    & $python build_app.py
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo compilar la aplicación.' }

    $webview = Join-Path $PSScriptRoot 'build\MicrosoftEdgeWebview2Setup.exe'
    Invoke-WebRequest 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $webview
    $signature = Get-AuthenticodeSignature -LiteralPath $webview
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notlike 'CN=Microsoft Corporation,*') {
        throw 'No se pudo validar el instalador de WebView2 de Microsoft.'
    }
    $compiler = Get-Command 'ISCC.exe' -ErrorAction SilentlyContinue
    if ($compiler) {
        $iscc = $compiler.Source
    } else {
        $iscc = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Inno Setup 6\ISCC.exe'
    }
    & $iscc /Qp 'packaging\windows.iss'
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo generar el instalador.' }
    Get-FileHash -LiteralPath 'dist\QaesDownloader-Windows-x64.exe' -Algorithm SHA256
} finally {
    Pop-Location
}
