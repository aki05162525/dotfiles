{ pkgs, ... }:

let
  # 一時的な上書き: attestation の不具合(jdx/mise#16409)で mise upgrade pnpm が止まるため、
  # 修正を含む 2026.12.6 を先に入れる。nixpkgs が 2026.12.2 以上になったら
  # (NixOS/nixpkgs#599762 または #597104 のマージ後)この let ごと削除し、標準パッケージに戻す。
  # 上書きした版はバイナリキャッシュがないため手元でビルドされる。
  # テストのビルドは本体と同じくらい時間がかかり、メモリ 15GB のマシンで OOM になったため doCheck = false にする。
  mise = pkgs.mise.overrideAttrs (
    finalAttrs: old: {
      version = "2026.12.6";
      src = pkgs.fetchFromGitHub {
        owner = "jdx";
        repo = "mise";
        tag = "v${finalAttrs.version}";
        hash = "sha256-pNRzCKQ2bY4ljzJu6IunfXt1G6s7JKQVljOJh5nqH48=";
      };
      cargoDeps = pkgs.rustPlatform.fetchCargoVendor {
        inherit (finalAttrs) pname version src;
        hash = "sha256-G3mzWcUTevz0fgkYBnFP1Ne/thOS/5RKUTL2pWTD1lY=";
      };
      doCheck = false;
      # nixpkgs#599762 と同じく、2026.12.x で sandbox 内では通らないテストを除外する(doCheck を戻すとき用)。
      checkFlags = old.checkFlags ++ [
        "--skip"
        "backend::cargo::native_binstall::tests::cargo_registry_config_sends_the_install_to_cargo"
        "--skip"
        "plugins::system_plugins::tests::"
        "--skip"
        "config::config_file::typed_consent::tests::ownership_checks_each_link_on_the_way"
        "--skip"
        "config::config_file::typed_consent::tests::ownership_checks_the_directories_a_link_leads_through"
        "--skip"
        "sandbox::landlock::tests::test_network_only_sandbox_keeps_reparenting_an_outer_sandbox_allows"
      ];
    }
  );
in
{
  programs.mise = {
    enable = true;
    enableZshIntegration = true;
    # 通常は標準パッケージを使い、nixpkgs のバイナリキャッシュを利用できるようにする。
    # doCheck などを上書きすると別の derivation になり、独自ビルドが必要になり得る。
    package = mise;
    globalConfig = {
      tools = {
        node = "26";
        go = "1.26";
        # macOS 同梱の Python 3.9 では pip の要求(>=3.10)を満たせないため mise で管理する。
        python = "3.14";
        # Node 25 から corepack が同梱されないため、pnpm 本体は mise で入れる。
        # プロジェクトごとの版は package.json の packageManager を pnpm 自身が読んで切り替える。
        pnpm = "latest";
      };
    };
  };
}
