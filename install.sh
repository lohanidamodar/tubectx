#!/bin/sh
# Installs the newest tubectx for this user on macOS or Linux:
#   curl -fsSL https://raw.githubusercontent.com/lohanidamodar/tubectx/main/install.sh | sh
set -eu
case "$(uname -s)" in
  Darwin) os=macos ;;
  Linux) os=linux ;;
  *) echo "No ready-made program for $(uname -s)" >&2; exit 1 ;;
esac
case "$(uname -m)" in
  x86_64 | amd64) cpu=x64 ;;
  arm64 | aarch64) cpu=arm64 ;;
  *) echo "No ready-made program for $(uname -m)" >&2; exit 1 ;;
esac
name="tubectx-$os-$cpu"
base="${TUBECTX_DOWNLOAD_URL:-https://github.com/lohanidamodar/tubectx/releases/latest/download}"
folder="${TUBECTX_BIN:-$HOME/.local/bin}"
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
curl -fsSL "$base/$name" -o "$temp/$name"
curl -fsSL "$base/SHA256SUMS.txt" -o "$temp/sums"
grep " $name\$" "$temp/sums" > "$temp/sum"
(cd "$temp" && if command -v sha256sum >/dev/null; then sha256sum -c sum; else shasum -a 256 -c sum; fi) >/dev/null
mkdir -p "$folder"
chmod +x "$temp/$name"
mv "$temp/$name" "$folder/tubectx"
echo "Installed $("$folder/tubectx" --version) in $folder"
case ":$PATH:" in *":$folder:"*) ;; *) echo "Add $folder to your PATH to use it everywhere." ;; esac
