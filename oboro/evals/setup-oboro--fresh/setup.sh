set -e
mkdir -p "$HOME/.config/doom" "$HOME/notes/roam"
cat > "$HOME/.config/doom/config.el" <<'EOF'
;;; config.el -*- lexical-binding: t; -*-

(setq org-directory "~/notes/")
(setq org-roam-directory "~/notes/roam/")

(after! org
  (setq org-capture-templates
        '(("m" "メモ" plain
           (file (lambda ()
                   (expand-file-name
                    (concat (format-time-string "%Y%m%d") "-" (read-string "タイトル: ") ".org")
                    "~/notes/roam/")))
           ":PROPERTIES:\n:ID: %(org-id-new)\n:END:\n#+TITLE: %^{タイトル}\n#+FILETAGS: :memo:\n"))))
EOF
cat > "$HOME/notes/roam/20261101-first.org" <<'EOF'
:PROPERTIES:
:ID: 6a1d2c3e-1111-4c2b-9a0e-0f3e5a7b8c9d
:END:
#+TITLE: first
#+FILETAGS: :memo:
EOF
