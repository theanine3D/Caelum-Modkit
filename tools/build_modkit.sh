#!/bin/sh
# Build Caelum Modkit's native helpers on Linux. Needs g++, plus Python 3.11+ with Tk and Pillow to run it:
#   Debian/Ubuntu: sudo apt install g++ libgl-dev libx11-dev python3-tk python3-pil python3-pil.imagetk
# RVZ and other compressed images use libnod: fetched once from its official release, pinned by SHA-256.
# Without curl or a network the helpers still build, and plain ISO/GCM images still work.
set -eu
tools=$(cd "$(dirname "$0")" && pwd)
kit="$tools/caelum_modkit"
compiler=${CXX:-g++}
ccompiler=${CC:-cc}
mkdir -p "$kit/bin"
"$compiler" -std=c++17 -O2 -Wall -Wextra -Werror -shared -fPIC "$kit/scan_codec.cpp" -o "$kit/bin/libscan_codec.so"
# Server modpacks: sealing with Caelum's own code (caelum/shared/server_pack.hpp + Monocypher, built as C++)
"$compiler" -std=c++20 -O2 -Wall -Wextra -Werror -shared -fPIC -x c++ "$tools/../caelum/shared/monocypher/monocypher.c" -x none "$kit/server_pack_lib.cpp" -o "$kit/bin/libserver_pack.so"
"$compiler" -std=c++17 -O2 -Wall -Wextra -Werror -shared -fPIC "$kit/gpu_view.cpp" -lGL -lX11 -o "$kit/bin/libgpu_view.so"
"$compiler" -std=c++17 -O2 -Wall -Wextra -Werror -I "$tools/../third_party/xxhash" -I "$tools/../caelum/build_aurora/_deps/xxhash-src" "$kit/gvm_bridge.cpp" -o "$kit/bin/gvm_bridge"
# g++ builds this .c as C++, the same as tools/build_modkit.ps1.
"$compiler" -std=c++17 -O2 -Wall -Wextra -Werror -I "$tools/../DolRecomp/src" -I "$tools/../caelum/runtime" "$kit/card_bridge.cpp" "$tools/../caelum/runtime/canonical_card.c" -o "$kit/bin/card_bridge"
"$compiler" -std=c++17 -O2 -Wall -Wextra -Werror "$kit/adx_bridge.cpp" -o "$kit/bin/adx_bridge"
# Compile the actual C port/CPU sources as C, including Ninja's native normal
# estimates. Imported player code keeps its own warning policy.
"$ccompiler" -std=gnu11 -O2 -fno-builtin-sincos -fno-strict-aliasing -fwrapv \
    -ffunction-sections -fdata-sections -I "$tools/../DolRecomp/src" \
    -I "$tools/../caelum/port" -I "$tools/../caelum/port/generated" -I "$tools/../caelum/runtime" \
    "$kit/character_bridge.c" "$tools/../caelum/port/render/z_character_morph.c" "$tools/../caelum/port/render/z_character_parts.c" \
    "$tools/../caelum/port/render/ninja.c" "$tools/../DolRecomp/src/core/cpu.c" \
    -Wl,--gc-sections -lm -o "$kit/bin/character_bridge"
if [ ! -f "$kit/bin/libnod.so" ]; then
    # Same version as aurora-source/cmake/AuroraDependencyVersions.cmake.
    nod_version=v2.0.0-alpha.12
    case "$(uname -m)" in
        x86_64) nod_arch=x86_64; nod_sha=920adb1d2386c8728e0521f8d52809057c04bd46913433a0000ee0931d08d69f ;;
        aarch64) nod_arch=aarch64; nod_sha=6872dd3d45d9e688012db30f0a75b10702b8520b5b550ea6b50e9f6d458b05b3 ;;
        *) nod_arch= ;;
    esac
    fetch=$(mktemp -d)
    if [ -z "$nod_arch" ]; then
        echo "No libnod package for this CPU: RVZ images won't open. Plain ISO/GCM still work."
    elif curl -fsSL -o "$fetch/nod.tar.gz" "https://github.com/encounter/nod/releases/download/$nod_version/libnod-linux-$nod_arch.tar.gz" \
        && echo "$nod_sha  $fetch/nod.tar.gz" | sha256sum -c --quiet - \
        && tar -xzf "$fetch/nod.tar.gz" -C "$fetch"; then
        cp "$(find "$fetch" -name 'libnod.so*' | sort | head -1)" "$kit/bin/libnod.so"
        echo "Installed libnod $nod_version ($nod_arch)."
    else
        echo "Could not fetch libnod: RVZ images won't open. Plain ISO/GCM still work."
    fi
    rm -rf "$fetch"
fi
cat > "$kit/caelum-modkit" <<EOF
#!/bin/sh
exec python3 "$tools/modkit.py" "\$@"
EOF
chmod +x "$kit/caelum-modkit"
echo "Built. Start Modkit with: $kit/caelum-modkit"
