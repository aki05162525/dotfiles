#!/usr/bin/env bash
# home-manager/wezterm/default.nix の weztermWslConfig activation から
# builtins.readFile 経由で展開される。HOME / DRY_RUN / run は HM 側が提供する。
# テスト時は WEZTERM_* 環境変数でパスや Windows コマンドを差し替える。

src="${WEZTERM_SYNC_SRC:-$HOME/dotfiles/wezterm}"
proc_version="${WEZTERM_PROC_VERSION:-/proc/version}"
mnt_c="${WEZTERM_MNT_C:-/mnt/c}"
cmd_exe="${WEZTERM_CMD_EXE:-/mnt/c/Windows/System32/cmd.exe}"
wslpath_bin="${WEZTERM_WSLPATH_BIN:-/usr/bin/wslpath}"

# 非 WSL の Linux では何もしない。
if ! grep -qiE 'microsoft|wsl' "$proc_version" 2>/dev/null; then
  exit 0
fi

# コピーや削除を始める前に、ソース側の必須ファイルの存在を確認する。
if [ ! -f "$src/wezterm.lua" ] || [ ! -f "$src/loader.lua" ]; then
  echo "wezterm: $src の必須ファイルが見つからないためスキップしました。" >&2
  exit 0
fi

# activation は最小 PATH で走るため wslpath / cmd.exe を絶対パスで呼ぶ。
# 空文字を wslpath に渡すと '.' になるので、変換前にも検証する。
if ! win_profile="$(cd "$mnt_c" && "$cmd_exe" /c 'echo %USERPROFILE%' 2>/dev/null)"; then
  echo "wezterm: Windows ホームの取得に失敗したためスキップしました。" >&2
  exit 0
fi
win_profile="$(printf '%s' "$win_profile" | tr -d '\r')"
if [ -z "$win_profile" ] || ! win_home="$("$wslpath_bin" -u "$win_profile")"; then
  echo "wezterm: Windows ホームの変換に失敗したためスキップしました。" >&2
  exit 0
fi
if [[ "$win_home" != /* ]] || [ ! -d "$win_home" ]; then
  echo "wezterm: Windows ホームを特定できないためスキップしました。" >&2
  exit 0
fi

is_managed_bootstrap() {
  local file="$1"
  local first_line=""
  local actual_body=""
  local expected_legacy_body=""
  IFS= read -r first_line <"$file" || true
  first_line="${first_line%$'\r'}"
  case "$first_line" in
  'WEZTERM_DOTFILES_CONFIG_DIR = os.getenv("USERPROFILE") .. "/.config/wezterm"')
    return 0
    ;;
  'WEZTERM_DOTFILES_CONFIG_DIR = "//wsl.localhost/'*'/wezterm"')
    actual_body="$(tail -n +2 "$file" | tr -d '\r')"
    expected_legacy_body="$(
      cat <<'EOF'
-- WezTerm config ローダー。Windows 側の ~/.wezterm.lua として
-- scripts/install-wezterm-config.sh が生成する。
-- WEZTERM_DOTFILES_CONFIG_DIR(設定実体のディレクトリ)はスクリプトが
-- このファイルの先頭に書き込むので、ここでは定義しない。
package.path = WEZTERM_DOTFILES_CONFIG_DIR .. "/?.lua;" .. package.path

return dofile(WEZTERM_DOTFILES_CONFIG_DIR .. "/wezterm.lua")
EOF
    )"
    [ "$actual_body" = "$expected_legacy_body" ]
    ;;
  *)
    return 1
    ;;
  esac
}

dest="$win_home/.config/wezterm"
if [ -L "$dest" ] || { [ -e "$dest" ] && [ ! -d "$dest" ]; }; then
  echo "wezterm: $dest は通常のディレクトリではないため中断しました。" >&2
  exit 1
fi
if [ -d "$dest" ] && [ "$dest" -ef "$src" ]; then
  echo "wezterm: $dest がコピー元と同じディレクトリのため中断しました。" >&2
  exit 1
fi
run mkdir -p "$dest"

# repo の wezterm モジュールを Windows 側へミラー(loader と .example は除外)。
# 同一ファイルシステム上の一時ファイル経由で差し替え、途中の内容を WezTerm に読ませない。
for f in "$src"/*.lua; do
  [ -f "$f" ] || continue
  base="$(basename "$f")"
  case "$base" in
  loader.lua) continue ;;
  esac
  if [ -L "$dest/$base" ] || { [ -e "$dest/$base" ] && [ ! -f "$dest/$base" ]; }; then
    echo "wezterm: $dest/$base は通常ファイルではないため中断しました。" >&2
    exit 1
  fi
  if ! cmp -s "$f" "$dest/$base"; then
    if [[ -v DRY_RUN ]]; then
      run cp "$f" "$dest/$base"
    else
      if ! tmp="$(mktemp "$dest/.${base}.tmp.XXXXXX")"; then
        echo "wezterm: $dest/$base 用の一時ファイル作成に失敗しました。" >&2
        exit 1
      fi
      if ! cp "$f" "$tmp" || ! run mv -fT "$tmp" "$dest/$base"; then
        rm -f "$tmp"
        echo "wezterm: $dest/$base の更新に失敗しました。" >&2
        exit 1
      fi
      echo "wezterm: $dest/$base を更新しました。"
    fi
  fi
done

# コピー元にない lua と loader.lua をコピー先から削除する。
# workspace.local.lua はコピー元に存在する限り残す。
for f in "$dest"/*.lua; do
  if [ ! -e "$f" ] && [ ! -L "$f" ]; then
    continue # glob 無マッチ対策
  fi
  base="$(basename "$f")"
  if [ ! -f "$src/$base" ] || [ "$base" = loader.lua ]; then
    run rm -f "$f"
    if [[ ! -v DRY_RUN ]]; then
      echo "wezterm: $f を削除しました(コピー対象外のため)。"
    fi
  fi
done

# Windows 側エントリ ~/.wezterm.lua を生成(コピー先を指す bootstrap)。
target="$win_home/.wezterm.lua"
if [ -L "$target" ] || { [ -e "$target" ] && [ ! -f "$target" ]; }; then
  echo "wezterm: $target は通常ファイルではないため上書きしません。" >&2
  exit 0
fi
if [ -f "$target" ] && ! is_managed_bootstrap "$target"; then
  echo "wezterm: $target は dotfiles 管理外のため上書きしません。" >&2
  exit 0
fi

# メモリ上で比較し、dry-run では一時ファイルも作らない。
bootstrap="$(
  printf '%s\n' 'WEZTERM_DOTFILES_CONFIG_DIR = os.getenv("USERPROFILE") .. "/.config/wezterm"'
  cat "$src/loader.lua"
)"
if [ -f "$target" ] && cmp -s <(printf '%s\n' "$bootstrap") "$target"; then
  exit 0
fi
if [[ -v DRY_RUN ]]; then
  echo "wezterm: $target を更新する予定です(dry-run)。"
  exit 0
fi
if ! tmp="$(mktemp "$win_home/.wezterm.lua.tmp.XXXXXX")"; then
  echo "wezterm: $target 用の一時ファイル作成に失敗しました。" >&2
  exit 1
fi
if ! printf '%s\n' "$bootstrap" >"$tmp" || ! run mv -fT "$tmp" "$target"; then
  rm -f "$tmp"
  echo "wezterm: $target の更新に失敗しました。" >&2
  exit 1
fi
echo "wezterm: $target を更新しました。"
