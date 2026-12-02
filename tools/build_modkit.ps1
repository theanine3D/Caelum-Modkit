# MinGW-w64: -Compiler <path to g++.exe>, else %CAELUM_MINGW%\bin\g++.exe, else g++ on PATH
param([string]$Compiler = $(if ($env:CAELUM_MINGW) { Join-Path $env:CAELUM_MINGW 'bin/g++.exe' } else { 'g++.exe' }), [string]$CCompiler = '')
$ErrorActionPreference = 'Stop'
if (!$CCompiler) {
    $compilerCommandPath = (Get-Command $Compiler -ErrorAction Stop).Source
    $CCompiler = Join-Path (Split-Path $compilerCommandPath) 'gcc.exe'
}
$modkitRoot = Join-Path $PSScriptRoot 'caelum_modkit'
$pythonPath = (Get-Command python.exe -ErrorAction Stop).Source
$pythonWindowed = Join-Path (Split-Path $pythonPath) 'pythonw.exe'
if (!(Test-Path -LiteralPath $pythonWindowed)) { throw 'pythonw.exe not found beside python.exe.' }
& $pythonPath -c 'import tkinter; import sys; assert sys.version_info >= (3,11)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ with Tk is required.' }
New-Item -ItemType Directory -Force (Join-Path $modkitRoot 'bin') | Out-Null
# libnod (RVZ and other compressed disc images): Caelum's own graphics build when it is beside the Modkit, else the
# official release package, pinned by SHA-256 (same version as aurora-source/cmake/AuroraDependencyVersions.cmake).
$nodSource = Join-Path $PSScriptRoot '../caelum/build_aurora/_deps/nod_prebuilt-src/bin/nod.dll'
if (!(Test-Path -LiteralPath $nodSource)) {
    $nodVersion = 'v2.0.0-alpha.12'
    $nodSha256 = 'C9DFECF8E52066A5222F3CB1CAD18D0740C958CE65BF60CB84E780A3856ED881'
    $nodDir = Join-Path $modkitRoot 'bin/nod_package'
    $nodSource = Join-Path $nodDir 'bin/nod.dll'
    if (!(Test-Path -LiteralPath $nodSource)) {
        New-Item -ItemType Directory -Force $nodDir | Out-Null
        $nodArchive = Join-Path $nodDir 'libnod-windows-x86_64.tar.gz'
        Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/encounter/nod/releases/download/$nodVersion/libnod-windows-x86_64.tar.gz" -OutFile $nodArchive
        if ((Get-FileHash -LiteralPath $nodArchive -Algorithm SHA256).Hash -ne $nodSha256) { throw 'The libnod download does not match its pinned SHA-256.' }
        & tar -xzf $nodArchive -C $nodDir
        if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $nodSource)) { throw 'Could not unpack libnod.' }
    }
}
$nodTarget = Join-Path $modkitRoot 'bin/nod.dll'
if (!(Test-Path -LiteralPath $nodTarget) -or (Get-FileHash -LiteralPath $nodSource).Hash -ne (Get-FileHash -LiteralPath $nodTarget).Hash) {
    Copy-Item -LiteralPath $nodSource -Destination $nodTarget
}
$config = "[runtime]`r`npythonw=$pythonWindowed`r`nentry=$(Join-Path $PSScriptRoot 'modkit.py')`r`n"
& $Compiler -std=c++17 -O2 -Wall -Wextra -Werror -shared -static (Join-Path $modkitRoot 'scan_codec.cpp') -o (Join-Path $modkitRoot 'bin/scan_codec.dll')
if ($LASTEXITCODE -ne 0) { throw 'Modkit scan codec build failed.' }
# Server modpacks: sealing with Caelum's own code (caelum/shared/server_pack.hpp + Monocypher, built as C++)
& $Compiler -std=c++20 -O2 -Wall -Wextra -Werror -shared -static -x c++ (Join-Path $PSScriptRoot '../caelum/shared/monocypher/monocypher.c') -x none (Join-Path $modkitRoot 'server_pack_lib.cpp') -lbcrypt -o (Join-Path $modkitRoot 'bin/server_pack.dll')
if ($LASTEXITCODE -ne 0) { throw 'Modkit server modpack helper build failed.' }
Set-Content -LiteralPath (Join-Path $modkitRoot 'runtime.ini') -Value $config -Encoding Unicode
& $Compiler -std=c++17 -O2 -Wall -Wextra -Werror -shared -static (Join-Path $modkitRoot 'gpu_view.cpp') -lopengl32 -lgdi32 -luser32 -o (Join-Path $modkitRoot 'bin/gpu_view.dll')
if ($LASTEXITCODE -ne 0) { throw 'Modkit GPU viewport build failed.' }
& $Compiler -std=c++17 -O2 -Wall -Wextra -Werror -static -municode -I (Join-Path $PSScriptRoot '../third_party/xxhash') -I (Join-Path $PSScriptRoot '../caelum/build_aurora/_deps/xxhash-src') (Join-Path $modkitRoot 'gvm_bridge.cpp') -o (Join-Path $modkitRoot 'bin/gvm_bridge.exe')
if ($LASTEXITCODE -ne 0) { throw 'Modkit GVM codec bridge build failed.' }
& $Compiler -std=c++17 -O2 -Wall -Wextra -Werror -static -municode -I (Join-Path $PSScriptRoot '../DolRecomp/src') -I (Join-Path $PSScriptRoot '../caelum/runtime') (Join-Path $modkitRoot 'card_bridge.cpp') (Join-Path $PSScriptRoot '../caelum/runtime/canonical_card.c') -o (Join-Path $modkitRoot 'bin/card_bridge.exe')
if ($LASTEXITCODE -ne 0) { throw 'Modkit card normalizer build failed.' }
& $Compiler -std=c++17 -O2 -Wall -Wextra -Werror -static -municode (Join-Path $modkitRoot 'adx_bridge.cpp') -o (Join-Path $modkitRoot 'bin/adx_bridge.exe')
if ($LASTEXITCODE -ne 0) { throw 'Modkit ADX codec build failed.' }
& $CCompiler -std=gnu11 -O2 -fno-builtin-sincos -fno-strict-aliasing -fwrapv -ffunction-sections -fdata-sections -static -municode -I (Join-Path $PSScriptRoot '../DolRecomp/src') -I (Join-Path $PSScriptRoot '../caelum/port') -I (Join-Path $PSScriptRoot '../caelum/port/generated') -I (Join-Path $PSScriptRoot '../caelum/runtime') (Join-Path $modkitRoot 'character_bridge.c') (Join-Path $PSScriptRoot '../caelum/port/render/z_character_morph.c') (Join-Path $PSScriptRoot '../caelum/port/render/z_character_parts.c') (Join-Path $PSScriptRoot '../caelum/port/render/ninja.c') (Join-Path $PSScriptRoot '../DolRecomp/src/core/cpu.c') '-Wl,--gc-sections' -lm -o (Join-Path $modkitRoot 'bin/character_bridge.exe')
if ($LASTEXITCODE -ne 0) { throw 'Modkit character deformation helper build failed.' }
$windres = Join-Path (Split-Path $Compiler) 'windres.exe'
# The launcher's icon: Caelum's icon in red (tools/make_modkit_icon.py writes res/caelum_modkit.ico)
Push-Location $modkitRoot
& $windres 'launcher.rc' -O coff -o 'bin/launcher_res.o'
Pop-Location
if ($LASTEXITCODE -ne 0) { throw 'windres failed for launcher.rc' }
& $Compiler -std=c++17 -O2 -Wall -Wextra -Werror -static -municode -mwindows (Join-Path $modkitRoot 'launcher.cpp') (Join-Path $modkitRoot 'bin/launcher_res.o') -luser32 -o (Join-Path $modkitRoot 'Caelum Modkit.exe')
if ($LASTEXITCODE -ne 0) { throw 'Caelum Modkit launcher build failed.' }
Get-Item -LiteralPath (Join-Path $modkitRoot 'Caelum Modkit.exe') | Select-Object FullName, Length
