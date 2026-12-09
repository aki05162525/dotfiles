# ツール管理の役割分担

Nix は共通 CLI、mise は言語ランタイムと pnpm 本体を管理し、プロジェクトの pnpm の版は pnpm 自身が切り替える。

## 全体像

```
Nix (Home Manager)
  ├─ APM 本体
  │   └─ 全プロジェクト共通の Agent Skills(宣言: apm/apm.yml)
  └─ mise本体, 各種CLI(git, gh, direnv, starship, jq, ...) を管理
      └─ mise
          ├─ Node, Go など言語ランタイムのバージョンを管理
          └─ pnpm 本体
              └─ package.json の packageManager の版に自分で切り替える
                  └─ pnpm install
                          └─ プロジェクト依存パッケージ
```

## レイヤー別役割

| レイヤー | 役割 | 何を管理するか | 設定場所 |
|---|---|---|---|
| Nix (Home Manager) | グローバルCLIツールの導入と設定の宣言的管理 | mise本体, git, gh, direnv, starship など | `~/dotfiles/home-manager/` |
| mise | 言語ランタイムのバージョン管理 | Node, Go, Python, Terraform など | グローバル: `~/.config/mise/config.toml` ([`home-manager/mise/default.nix`](../home-manager/mise/default.nix) から Nix 管理) / プロジェクト: `.tool-versions` |
| pnpm (`manage-package-manager-versions`) | プロジェクトごとの pnpm のバージョン切替 | pnpm のバージョン | プロジェクトの `package.json` の `packageManager` フィールド |
| direnv | プロジェクト別の環境変数 | DATABASE_URL, API_KEY など | プロジェクトの `.envrc` |
| APM (本体は Nix で導入) | 共通 Agent Skills | 全プロジェクト共通スキル | 宣言: `apm/apm.yml` / 導入先: `~/.claude/skills/`・`~/.agents/skills/`・`~/.gemini/antigravity-cli/skills/` |
| 各パッケージマネージャ (pnpm, npm, cargo, go等) | プロジェクト依存ライブラリ | npm パッケージ, crate など | プロジェクトの `package.json`, `Cargo.toml` など |

## なぜこの構造か

共通 CLI は Nix で揃え、プロジェクトごとに異なるランタイムとパッケージマネージャのバージョンは `.tool-versions` と `package.json` で指定する。

## よくある疑問

### pnpm

本体はグローバルの mise で入れ、プロジェクトごとの版は `package.json` の `packageManager` で揃える。pnpm 10 は `manage-package-manager-versions` が既定で有効で、`packageManager` の版を自分でダウンロードして切り替える。これで lock file の不要な差分を防ぐ。

corepack は使わない。Node 25 から Node に同梱されなくなり、Node の版を入れるたびに別途入れる必要があるため。yarn は使わない。

### Node

mise で管理し、プロジェクトごとの `.tool-versions` を git で共有する。Nix の devShell でも切り替えられるが、この構成では `.tool-versions` を使う。グローバルのランタイムは `~/.config/mise/config.toml` が読み取り専用の Nix symlink のため、`mise use -g` ではなく [`home-manager/mise/default.nix`](../home-manager/mise/default.nix) を編集する。

### グローバル CLI

jq / fzf / ripgrep などは Nix で管理する。プロジェクト別の切替は不要で、`flake.lock` と `home-manager switch` で各マシンに同じバージョンを導入できる。

### AI CLI

claude / codex / gemini は公式インストーラで管理する。Nix store は読み取り専用で自己更新が `EROFS` で失敗するため、Nix には入れない。

### T3 Code CLI

公式インストーラで `~/.local/bin/t3` に導入し、`t3 update` で更新する。

Home Manager は `~/.local/bin` の PATH 設定を管理する。
自己更新できるよう CLI 本体は Nix store に置かず、Desktop が配置する WSL runtime のハッシュ付きパスも固定しない。
導入手順は [セットアップの T3 Code CLI](./setup.md#t3-code-cli) を参照。

### Rust

cargo / rustc は Rust 公式の rustup で管理する。`stable` / `nightly` の切替や `rust-analyzer` との連携も rustup に任せる。

全プロジェクト共通の `~/.cargo/config.toml` と sccache は [`home-manager/cargo/default.nix`](../home-manager/cargo/default.nix) で管理する。エージェントが worktree ごとに同時にビルドしてもディスクが詰まらないよう、1 回のビルドの並列数を 6 に抑え、dev / test のデバッグ情報を行番号だけにし、依存クレートのコンパイル結果を sccache(上限 30 GiB、`~/.cache/sccache`)で共有する。`~/.cargo/config.toml` は読み取り専用の Nix symlink なので、変更はこのファイルで行う。
