set -e
# The notes live outside the working directory, as on a real machine.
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
