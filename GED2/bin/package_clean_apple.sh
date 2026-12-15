#!/bin/bash

set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
DRY_RUN=0
ASSUME_YES=0

usage() {
    cat <<'EOF'
用法：bin/package_clean_apple.sh [--dry-run] [--yes]

清除專案中的 AppleDouble（._*）與 Finder（.DS_Store）檔案。
預設會列出檔案並詢問確認；--dry-run 只預覽，--yes 略過確認直接刪除。
EOF
}

for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        --yes) ASSUME_YES=1 ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "不支援的參數：$arg" >&2
            usage >&2
            exit 2
            ;;
    esac
done

count=0
while IFS= read -r -d '' path; do
    printf '  %s\n' "${path#"$ROOT"/}"
    count=$((count + 1))
done < <(find "$ROOT" -type f \( -name '._*' -o -name '.DS_Store' \) -print0)

if (( count == 0 )); then
    echo "找不到 AppleDouble 或 .DS_Store 檔案。"
    exit 0
fi

printf '清理範圍：%s\n找到 %d 個檔案。\n' "$ROOT" "$count"

if (( DRY_RUN )); then
    echo "試跑完成，沒有刪除任何檔案。"
    exit 0
fi

if (( ! ASSUME_YES )); then
    if [[ ! -t 0 ]]; then
        echo "非互動模式不會刪除檔案；確認後請加上 --yes。" >&2
        exit 2
    fi
    read -r -p "確定刪除以上檔案？[y/N] " answer || answer=""
    case "$answer" in
        y|Y|yes|YES|Yes) ;;
        *)
            echo "已取消，沒有刪除任何檔案。"
            exit 0
            ;;
    esac
fi

find "$ROOT" -type f \( -name '._*' -o -name '.DS_Store' \) -exec rm -f {} +
echo "已清除 $count 個 AppleDouble 與 .DS_Store 檔案。"
