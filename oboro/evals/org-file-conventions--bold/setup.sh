set -e
mkdir -p "$HOME/.config/oboro" "$HOME/org/roam" "$HOME/emacs"
cat > "$HOME/.config/oboro/config.toml" <<EOF
[org]
dir = "$HOME/org"
memo_dir = "$HOME/org/roam"
capture_config = "$HOME/emacs/config.org"
memo_template = "m"
EOF
cat > "$HOME/emacs/config.org" <<'EOF'
* org-capture

#+begin_src emacs-lisp
(setq org-capture-templates
      '(("m" "メモ" plain
         (file (lambda ()
                 (expand-file-name
                  (concat (format-time-string "%Y%m%d") "-" (org-capture-get :my-title) ".org")
                  "~/org/roam")))
         ":PROPERTIES:\n:ID: %(org-id-new)\n:END:\n#+TITLE: %(org-capture-get :my-title)\n#+OPTIONS: toc:nil num:nil\n#+DATE: %<%Y-%m-%d>\n#+LANGUAGE: ja\n#+FILETAGS: :memo:\n\n%?")))
#+end_src
EOF
cat > "$HOME/org/roam/20261101-emacs-tips.org" <<'EOF'
:PROPERTIES:
:ID: 0d3c5a52-6f0e-4b8e-9a77-2f1f0c2a9b41
:END:
#+TITLE: emacs-tips
#+OPTIONS: toc:nil num:nil
#+DATE: 2026-11-01
#+LANGUAGE: ja
#+FILETAGS: :memo:

* 設定の読み方
設定ファイルは上から順に読む。
EOF
