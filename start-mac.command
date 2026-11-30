#!/bin/sh
set -eu

cd -- "$(dirname -- "$0")"
root="$PWD"
runtime="$root/.runtime/macos-arm64"
local_python="$runtime/bin/python3.12"
python_url='https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%2B20261124-aarch64-apple-darwin-install_only_stripped.tar.gz'
python_sha256='9d6d9d0d85feda3f9cb4eb3e048f0fed21ed280feda087927eaa4fbc7124826f'

show_error() {
    /usr/bin/osascript - "$1" <<'APPLE' >/dev/null 2>&1
on run argv
    display dialog (item 1 of argv) with title "Penless Chart" buttons {"好"} default button "好"
end run
APPLE
}

confirm_download() {
    /usr/bin/osascript -e 'display dialog "此电脑缺少适用的 Python 3.12。是否联网下载约 24 MB 的便携运行环境？它只解压到当前文件夹。" with title "Penless Chart" buttons {"取消", "下载"} default button "下载" cancel button "取消"' >/dev/null 2>&1
}

usable_python() {
    [ -n "$1" ] && [ -x "$1" ] && "$1" -I -c 'import ensurepip, platform, sys, venv; sys.exit(not (sys.version_info[:2] == (3, 12) and platform.machine() == "arm64"))' >/dev/null 2>&1
}

find_python() {
    for candidate in "$local_python" "$(command -v python3.12 || true)" \
        /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 \
        /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12; do
        if usable_python "$candidate"; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

install_python() (
    /bin/mkdir -p -- "$root/.runtime" || exit 1
    lock="$root/.runtime/.install-lock"
    if ! /bin/mkdir -- "$lock" 2>/dev/null; then
        show_error "另一个窗口正在准备 Python。请等它完成后再打开。"
        exit 2
    fi
    temp=''
    cleanup() {
        if [ -n "$temp" ]; then /bin/rm -rf -- "$temp"; fi
        /bin/rmdir -- "$lock"
    }
    trap cleanup EXIT
    trap 'exit 1' HUP INT TERM
    if usable_python "$local_python"; then exit 0; fi
    temp="$(/usr/bin/mktemp -d "$root/.runtime/.download.XXXXXX")" || exit 1
    printf '%s\n' '正在下载便携 Python，完成后会自动打开工作台。'
    /usr/bin/curl --fail --location --proto '=https' --proto-redir '=https' \
        --retry 2 --connect-timeout 20 --max-time 300 --show-error \
        --output "$temp/python.tar.gz" "$python_url" || exit 1
    printf '%s  %s\n' "$python_sha256" "$temp/python.tar.gz" | /usr/bin/shasum -a 256 -c - || exit 1
    /usr/bin/tar -xzf "$temp/python.tar.gz" -C "$temp" || exit 1
    usable_python "$temp/python/bin/python3.12" || exit 1
    if [ -e "$runtime" ]; then
        /bin/mv -- "$runtime" "$temp/previous" || exit 1
    fi
    /bin/mv -- "$temp/python" "$runtime" || exit 1
)

if [ "$(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null || true)" != 1 ]; then
    show_error "这个版本的 Mac 启动脚本适用于 Apple Silicon。"
    exit 1
fi
if [ ! -d "$root/wheelhouse/macos-arm64" ] || [ ! -d "$root/wheelhouse/common" ]; then
    show_error "请完整解压发布页的离线 ZIP，再打开启动脚本。"
    exit 1
fi

if ! python="$(find_python)"; then
    if ! confirm_download; then exit 0; fi
    status=0
    install_python || status=$?
    if [ "$status" -eq 2 ]; then exit 0; fi
    if [ "$status" -ne 0 ]; then
        show_error "准备 Python 失败。请检查网络、磁盘空间和此文件夹的写入权限，再重试。"
        exit 1
    fi
    python="$local_python"
fi

exec "$python" -I "$root/launch.py" "$@"
