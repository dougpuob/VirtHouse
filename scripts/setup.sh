#!/usr/bin/env bash
# Also sourced by build.sh to use exactly the same local tools.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
root=$PWD
tools=$root/build
windows=x86_64-pc-windows-gnu
vh_only=false
run_tests=false
for arg in "$@"; do
    case "$arg" in
        --vh-only) vh_only=true ;;
        --test) [[ $0 != "${BASH_SOURCE[0]}" ]] || { echo 'Use ./scripts/build.sh --test' >&2; exit 2; }; run_tests=true ;;
        -h|--help)
            echo 'Usage: ./scripts/setup.sh [--vh-only]'
            echo '       ./scripts/build.sh [--vh-only] [--test]'
            echo 'Linux x86_64 (Ubuntu 24.04). Tools: build/; output: dist/. No service changes.'
            exit 0 ;;
        *) echo "Unknown option: $arg (see --help)" >&2; exit 2 ;;
    esac
done

[[ $(uname -sm) == 'Linux x86_64' ]] || { echo 'Requires x86_64 Linux.' >&2; exit 1; }
packages=()
command -v cc >/dev/null || packages+=(build-essential)
command -v curl >/dev/null || packages+=(curl ca-certificates)
command -v xz >/dev/null || packages+=(xz-utils)
if ! $vh_only; then
    python3 -c 'import sys; assert sys.version_info >= (3,11)' 2>/dev/null || packages+=(python3)
    python3 -m ensurepip --version >/dev/null 2>&1 || packages+=(python3-venv)
fi
if ((${#packages[@]})); then
    echo "Installing missing system prerequisites: ${packages[*]}"
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends "${packages[@]}"
fi

export CARGO_HOME=$tools/cargo RUSTUP_HOME=$tools/rustup
export CARGO_TARGET_DIR=$tools/target
export PATH="$CARGO_HOME/bin:$tools/mingw/usr/bin:$PATH"
export RUSTUP_TOOLCHAIN=1.100.1
mkdir -p "$tools"

fetch() {
    local url=$1 output=$2 digest=$3
    curl --proto '=https' -fsSL --retry 3 "$url" -o "$output"
    printf '%s  %s\n' "$digest" "$output" | sha256sum --check
}

if [[ ! -x $CARGO_HOME/bin/rustup ]]; then
    fetch https://static.rust-lang.org/rustup/archive/1.29.4/x86_64-unknown-linux-gnu/rustup-init \
        "$tools/rustup-init" dd881cd289f588cae10e098b675fe77e2dc66cba7246a2ef2381f33a0f363c13
    chmod +x "$tools/rustup-init"
    "$tools/rustup-init" -y --no-modify-path --profile minimal --default-toolchain none
fi
if [[ ! -x $RUSTUP_HOME/toolchains/$RUSTUP_TOOLCHAIN-x86_64-unknown-linux-gnu/bin/rustc ]]; then
    rustup toolchain install "$RUSTUP_TOOLCHAIN" --profile minimal --target "$windows" --no-self-update
fi
rustup target add "$windows"

# Extract the cross compiler locally when there is no system MinGW installation.
linker=x86_64-w64-mingw32-gcc-posix
if ! command -v "$linker" >/dev/null; then
    mkdir -p "$tools/debs"
    (
        cd "$tools/debs"
        apt-get download binutils-mingw-w64-x86-64 gcc-mingw-w64-x86-64-posix \
            gcc-mingw-w64-x86-64-posix-runtime mingw-w64-common mingw-w64-x86-64-dev
        for deb in *.deb; do dpkg-deb -x "$deb" "$tools/mingw"; done
    )
fi
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=$linker
cargo fetch --quiet --locked --manifest-path vh/Cargo.toml
rustc --version

if ! $vh_only; then
    python3 -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ required"'
    if [[ ! -x $tools/python/bin/python ]]; then python3 -m venv "$tools/python"; fi
    export PATH="$tools/python/bin:$tools/node/bin:$PATH"
    if ! cmp -s pyproject.toml "$tools/python/installed.toml" || [[ ! -x $tools/python/bin/pytest ]]; then
        python -m pip install --quiet --disable-pip-version-check hatchling -e '.[dev]'
        cp pyproject.toml "$tools/python/installed.toml"
    fi
    if [[ ! -x $tools/node/bin/npm ]]; then
        fetch https://nodejs.org/dist/v24.22.1/node-v24.22.1-linux-x64.tar.xz \
            "$tools/node.tar.xz" 6c172a9ab6718f7b801fb5a7bd486af2ee5e32758086a04b84fcce2aa77095e6
        mkdir -p "$tools/node"
        tar -xJf "$tools/node.tar.xz" --strip-components=1 -C "$tools/node"
    fi
    mkdir -p "$tools/ui"
    if ! cmp -s frontend/package-lock.json "$tools/ui/installed.lock" || \
       ! cmp -s frontend/package.json "$tools/ui/package.json" || [[ ! -x $tools/ui/node_modules/.bin/esbuild ]]; then
        cp frontend/package{,-lock}.json "$tools/ui/"
        npm --prefix "$tools/ui" ci --include=dev --no-fund --no-audit
        cp frontend/package-lock.json "$tools/ui/installed.lock"
    fi
    python --version
    node --version
fi
echo 'Build environment ready.'
