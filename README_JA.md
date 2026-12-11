[![简体中文](https://img.shields.io/badge/%E8%AF%AD%E8%A8%80-%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-334155?style=for-the-badge)](README.md) [![日本語](https://img.shields.io/badge/%E8%A8%80%E8%AA%9E-%E6%97%A5%E6%9C%AC%E8%AA%9E-10b981?style=for-the-badge)](README_JA.md)

# <img src="docs/logo.svg" width="26" align="absmiddle" alt="Konten Dojo" /> 魂天道場 (Konten Dojo) `v3.8.4`

Mortal-S42 をベースにした、完全無料のローカル日本麻雀 AI 学習・1v3 CPU 対戦・雀魂 / 天鳳牌譜検討ワークベンチ。

> 公式サイト：[**iqichen.github.io/konten-dojo**](https://iqichen.github.io/konten-dojo/) ｜ 動画解説（Bilibili）：[**インストール動画ガイド**](https://www.bilibili.com/video/BV1L1Cuz1EJL/)
>
> **ローカル AI 導入のヒント**：Codex / Claude Code / Antigravity などのローカル AI ツールをお使いの場合、このリポジトリ URL を渡して自動セットアップを任せるのが最も手軽です。

---

## クイックインストール（Windows / Python 3.12 推奨）

PowerShell を開いて、お使いの環境に合わせて 1 行コマンドを実行してください：

- **CPU 版（内蔵グラフィックス / AMD GPU 向け）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; ./.venv/Scripts/python.exe -m pip install https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl; ./.venv/Scripts/python.exe -m pip install -r requirements.txt; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://huggingface.co/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```
- **GPU 版（NVIDIA GPU 10倍高速化；RTX 50 シリーズは `cu128` を `cu130` に変更）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; ./.venv/Scripts/python.exe -m pip install https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl; ./.venv/Scripts/python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128; ./.venv/Scripts/python.exe -m pip install -r requirements.txt; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://huggingface.co/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```

起動方法：フォルダ内の `启动魂天道场.bat` をダブルクリックすると、自動で `http://127.0.0.1:8765` が開きます。

### 雀魂牌譜検討 Tampermonkey スクリプト（`v3.2.2`）
1. ブラウザ（Chrome / Edge）に **Tampermonkey** をインストールします。
2. [**スクリプトをインストール / 更新 (`v3.2.2`)**](https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js)（または道場起動中に [`http://127.0.0.1:8765/konten-dojo.user.js`](http://127.0.0.1:8765/konten-dojo.user.js) を開きます）。
3. 雀魂の牌譜再生画面を開くだけで、4 人分の Mortal 評価・プロセス運気スコア・悪手リストが自動表示されます（リアルタイム対局には一切介入しません）。

---

## 主な機能

> [!IMPORTANT]
> **コミュニティ派生版・エコシステム募集（MIT License）**  
> 本リポジトリは **Pure Python × 四人麻雀 × ブラウザ版** に特化しています。MIT ライセンスのもと、**三人麻雀（サンマ）対応版** や **PC クライアント専用ツール** などの派生プロジェクト開発を歓迎します（公開の際は Issue にてお知らせいただければ README に相互リンクを掲載します）。

### 1. 何切るトレーニング（高精度戦術演習）
![何切る](docs/puzzle.png)

- **6 つの実戦シチュエーション**：総合ランダム / 牌効率 / 鳴き判断 / リーチ判断 / 現物なし押し引き / オーラス条件戦、さらに **4択 / 2択 / 自由切り** モードに対応。
- **モンテカルロ局面シミュレーション**：解答後に Mortal 候補順・有効牌・局収支シミュレーション（GPU 80～100 局、ワンクリックで **500 局精密計算**）を表示。
- **統一段位評価**：直近の Q 値損失に基づき、`雀傑未満` ～ `魂天・極` までのリアルタイム段位ゲージを算出します。

### 2. 一人打ち（1v3 CPU 実戦）
![一人打ち](docs/play.png)

- **柔軟な対局設定**：半荘戦 / 東風戦、AI 強さ（魂天 / 雀聖 / 雀豪 / 雀傑）を個別設定可能。初期座席は東・南・西・北のランダム配置。
- **検討・練習支援**：待った（同牌山やり直し）、局面保存、他家手牌透視（神視点）、ワンクリックで現巡を「何切る」へ転送して検討、終局時の 4 人分自動詳細解析に対応。

### 3. 牌譜管理 & 雀魂 / 天鳳リンク検討
![雀魂リアルタイム解析](docs/review.png)

- **URL 一発検討**：天鳳の牌譜 URL（`.mjlog` 自動取得）や雀魂の牌譜共有リンク（同ブラウザで一度雀魂にログイン済み・非シークレットモード）を貼り付けるだけで、4 人分の打牌スコア・運気スコア・悪手一覧を生成します。
- **悪手ドリル & 同牌山やり直し**：抽出された悪手（`Q 損失 ≥ 1.00`）をまとめて何切る問題集として復習したり、元の牌山のまま該当巡から打ち直すことができます（実装上の Q 損失 5 位以下の実打牌も自動で比較対象に追加されます）。

---

## ライセンス

[MIT License](LICENSE)
