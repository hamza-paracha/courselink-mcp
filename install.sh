#!/bin/sh
set -eu

PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
export PATH

if ! command -v uv >/dev/null 2>&1; then
    installer=$(mktemp)
    trap 'rm -f "$installer"' EXIT HUP INT TERM
    curl -LsSf https://astral.sh/uv/install.sh -o "$installer"
    UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh "$installer"
    rm -f "$installer"
    trap - EXIT HUP INT TERM
fi

uv tool install --force --python 3.13 git+https://github.com/hamza-paracha/brightside-mcp
tool="$(uv tool dir --bin)/brightside"
if [ ! -t 0 ] && ( : </dev/tty ) 2>/dev/null; then
    exec "$tool" setup "$@" </dev/tty
fi
exec "$tool" setup "$@"
