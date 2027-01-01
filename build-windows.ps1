[CmdletBinding()]
param(
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version = '1.0.0'
)

$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $builder = Join-Path $PSScriptRoot '.venv-build\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $builder)) {
        py -3.14 -m venv .venv-build
        if ($LASTEXITCODE -ne 0) { throw 'Instala Python 3.14 x64 para compilar.' }
    }

    $backend = & $builder -c "import sysconfig; print(sysconfig.get_platform())"
    if ($backend -ne 'win-amd64') { throw 'La compilación requiere Python para Windows x64.' }
    & $builder -m pip install --disable-pip-version-check -r requirements.txt 'pyinstaller==6.22.3'
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias de compilación.' }

    $iconPath = Join-Path $PSScriptRoot 'assets\qaes.ico'
    $buildArguments = @(
        '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--noupx',
        '--name', 'QaesDownloader', '--icon', $iconPath, '--add-data', ($iconPath + ':assets'),
        '--collect-submodules', 'yt_dlp.extractor', '--collect-submodules', 'yt_dlp.postprocessor',
        '--collect-all', 'yt_dlp_ejs', '--copy-metadata', 'yt-dlp-ejs',
        '--workpath', 'build', '--specpath', 'build', '--distpath', 'dist', 'app.py'
    )
    & $builder @buildArguments
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo generar QaesDownloader.exe.' }

    $package = Join-Path $PSScriptRoot 'dist\QaesDownloader'
    $licenses = Join-Path $package 'Licencias'
    New-Item -ItemType Directory -Path $licenses -Force | Out-Null
    Copy-Item -LiteralPath 'LICENSE','README.md' -Destination $package

    $pythonBase = & $builder -c "import sys; print(sys.base_prefix)"
    $pythonVersion = & $builder -c "import platform; print(platform.python_version())"
    Copy-Item -LiteralPath (Join-Path $pythonBase 'LICENSE.txt') -Destination (Join-Path $licenses 'Python.txt')

    $sitePackages = & $builder -c "import sysconfig; print(sysconfig.get_path('purelib'))"
    $sources = [System.Collections.Generic.List[string]]::new()
    $sources.Add('Avisos de las dependencias distribuidas con QaesDownloader.')
    $sources.Add("Python $pythonVersion   https://github.com/python/cpython/tree/v$pythonVersion")
    foreach ($dependency in @('yt_dlp','yt_dlp_ejs','certifi','brotli','pyinstaller')) {
        $metadata = Get-ChildItem -LiteralPath $sitePackages -Directory -Filter "$dependency-*.dist-info" |
            Select-Object -First 1
        $dependencyVersion = $metadata.Name -replace "^$dependency-" -replace '\.dist-info$'
        $pypiName = $dependency.Replace('_','-')
        $sources.Add("$pypiName $dependencyVersion   https://pypi.org/project/$pypiName/$dependencyVersion/#files")
        $notices = Get-ChildItem -LiteralPath $metadata.FullName -File -Recurse |
            Where-Object { $_.Name -match '^(LICENSE|COPYING|NOTICE)' }
        foreach ($notice in $notices) {
            Copy-Item -LiteralPath $notice.FullName -Destination (Join-Path $licenses "$pypiName-$($notice.Name)")
        }
    }

    $runtime = & $builder -c "import json, ssl, tkinter, sqlite3; t = tkinter.Tk(); t.withdraw(); print(json.dumps([t.tk.call('info', 'patchlevel'), t.tk.call('package', 'provide', 'Tk'), ssl.OPENSSL_VERSION.split()[1], sqlite3.sqlite_version])); t.destroy()" |
        ConvertFrom-Json
    $tclTag = "core-$($runtime[0].Replace('.','-'))"
    $tkTag = "core-$($runtime[1].Replace('.','-'))"
    $opensslTag = "openssl-$($runtime[2])"
    $notices = @{
        'Tcl.txt' = "https://raw.githubusercontent.com/tcltk/tcl/$tclTag/license.terms"
        'Tk.txt' = "https://raw.githubusercontent.com/tcltk/tk/$tkTag/license.terms"
        'OpenSSL.txt' = "https://raw.githubusercontent.com/openssl/openssl/$opensslTag/LICENSE.txt"
        'zlib-ng.txt' = 'https://raw.githubusercontent.com/zlib-ng/zlib-ng/develop/LICENSE.md'
    }
    foreach ($notice in $notices.GetEnumerator()) {
        Invoke-WebRequest -Uri $notice.Value -OutFile (Join-Path $licenses $notice.Key) -TimeoutSec 20
    }
    $sources.Add("Tcl $($runtime[0])   https://github.com/tcltk/tcl/tree/$tclTag")
    $sources.Add("Tk $($runtime[1])   https://github.com/tcltk/tk/tree/$tkTag")
    $sources.Add("OpenSSL $($runtime[2])   https://github.com/openssl/openssl/tree/$opensslTag")
    $sources.Add('zlib-ng   https://github.com/zlib-ng/zlib-ng')
    $sources.Add("SQLite $($runtime[3])   https://sqlite.org/copyright.html")
    $sources | Set-Content -LiteralPath (Join-Path $licenses 'Fuentes.txt') -Encoding utf8

    $zip = Join-Path $PSScriptRoot "dist\QaesDownloader-$Version-Windows-x64.zip"
    Compress-Archive -LiteralPath $package -DestinationPath $zip -CompressionLevel Optimal -Force
    Get-FileHash -LiteralPath $zip -Algorithm SHA256 | Format-List Algorithm,Hash,Path
} finally {
    Pop-Location
}
