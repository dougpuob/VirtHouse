#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/setup.sh"

mkdir -p dist
cargo_args=(--manifest-path vh/Cargo.toml --release --locked --offline)
cargo build "${cargo_args[@]}" --quiet
cargo build "${cargo_args[@]}" --quiet --target "$windows"
install -m 755 "$CARGO_TARGET_DIR/release/vh" "$CARGO_TARGET_DIR/$windows/release/vh.exe" dist/
dist/vh --version

if ! $vh_only; then
    python -m pip wheel --quiet --no-deps --no-build-isolation --disable-pip-version-check -w dist .
    # Build from a clean snapshot, never replace the live UI or its node_modules.
    stage=$(mktemp -d "$tools/ui/stage.XXXXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    cp -R frontend/{src,build-ui.mjs,build-novnc.mjs,index.html,package.json} "$stage/"
    ln -s "$tools/ui/node_modules" "$stage/node_modules"
    npm --prefix "$stage" run build
    mkdir -p dist/frontend/assets
    cp "$stage"/assets/app.{css,js} dist/frontend/assets/
    cp "$stage"/{index.html,novnc.js} frontend/{favicon.png,vnc.html,resource.json,images.json} dist/frontend/
fi

if $run_tests; then
    cargo test "${cargo_args[@]}"
    if ! $vh_only; then python -m pytest -q; fi
fi
echo "Build complete: $root/dist/"
