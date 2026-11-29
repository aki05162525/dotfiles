{
  pkgs,
  lib,
  config,
  ...
}:

{
  # macOS はリポジトリへリンクし、WSL2 は activation で Windows 側へコピーする。
  home.file.".config/wezterm" = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin {
    source = config.lib.file.mkOutOfStoreSymlink "${config.home.homeDirectory}/dotfiles/wezterm";
  };

  # wsl.localhost 越しの参照は遅く不安定なことがあるため、switch 時に
  # wezterm/ を %USERPROFILE%/.config/wezterm へミラーし、~/.wezterm.lua を生成する。
  # 本体は ./sync-wsl.sh に置き、非 WSL の Linux では実行しない。
  # Windows ホームが有効な絶対パスの場合だけ同一 FS 上で原子的に更新し、手書きファイルや特殊ファイルは上書きしない。
  home.activation.weztermWslConfig = lib.mkIf pkgs.stdenv.hostPlatform.isLinux (
    lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      (
        : "''${WEZTERM_SYNC_SRC:=${config.home.homeDirectory}/dotfiles/wezterm}"
        ${builtins.readFile ./sync-wsl.sh}
      )
    ''
  );
}
