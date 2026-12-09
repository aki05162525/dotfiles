{ pkgs, ... }:

{
  # コンパイル結果を worktree 間で共有する。エージェントが worktree ごとに
  # フルビルドしてディスクへ書き込む量を減らす。
  home.packages = [ pkgs.sccache ];

  # rustup の cargo が読む全プロジェクト共通の設定。
  # プロジェクトの .cargo/config.toml と Cargo.toml より優先度は低いが、
  # [profile] はここに書いたキーが Cargo.toml の同じキーを上書きする。
  home.file.".cargo/config.toml".text = ''
    [build]
    # 複数のエージェントが同時に cargo を動かしても詰まりにくいよう、
    # 1 回のビルドが使う並列数をコア数(16)より低く抑える。
    jobs = 6
    # 依存クレートのコンパイル結果を sccache から再利用する。
    # incremental なワークスペース内クレートはキャッシュされない。
    rustc-wrapper = "${pkgs.sccache}/bin/sccache"

    # デバッグ情報を行番号だけにして、書き込み量とリンク時間を減らす。
    # バックトレースの行番号は残る。test プロファイルは dev を継承する。
    [profile.dev]
    debug = "line-tables-only"
  '';

  # 既定の 10 GiB では Rust の大きな依存がすぐ追い出されるため広げる。
  xdg.configFile."sccache/config".text = ''
    [cache.disk]
    size = 32212254720 # 30 GiB
  '';
}
