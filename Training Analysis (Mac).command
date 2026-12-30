#!/bin/bash
# Double-click to create your training analysis (macOS).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. macOS will offer to install it (Command Line Tools) – then double-click again."
  xcode-select --install 2>/dev/null
  read -n1 -r -p "Press any key to close …"
  exit 1
fi
python3 intervals_training.py "$@"
echo
read -n1 -r -p "Done – press any key to close this window …"
