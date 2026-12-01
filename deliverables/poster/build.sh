#!/bin/bash
# Renders poster.html into the print files. Needs Google Chrome and poppler (pdftoppm).
#   poster_sheets.pdf            16 letter pages, landscape: print at 100%, with no scaling
#   sheets/sheet-A1.png ...      the same 16 sheets as 300 dpi images (3300 x 2550 px)
#   poster_assembled.pdf / .png  all 16 sheets placed on the 48 x 36 in board, as a preview
#   assembly_guide.pdf / .png    where each sheet goes
set -euo pipefail
cd "$(dirname "$0")"
here="$(pwd)"
chrome="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
profile="$(mktemp -d)"
trap 'rm -rf "$profile"' EXIT

pdf() {  # pdf <output.pdf> <page and query>
  "$chrome" --headless=new --disable-gpu --no-first-run --user-data-dir="$profile" \
    --no-pdf-header-footer --virtual-time-budget=4000 --print-to-pdf="$here/$1" "file://$here/$2" 2>/dev/null
}

pdf poster_sheets.pdf poster.html
pdf poster_assembled.pdf "poster.html?board"
pdf assembly_guide.pdf assembly_guide.html

rm -f sheets/sheet-*.png
pdftoppm -png -r 300 poster_sheets.pdf sheets/page
i=1
for row in A B C D; do
  for column in 1 2 3 4; do
    mv "sheets/page-$(printf '%02d' "$i").png" "sheets/sheet-$row$column.png"
    i=$((i + 1))
  done
done
pdftoppm -png -r 60 -singlefile poster_assembled.pdf poster_assembled
pdftoppm -png -r 200 -singlefile assembly_guide.pdf assembly_guide
echo "done: $(ls sheets | wc -l | tr -d ' ') sheets"

# lighter copies of the sheets for the web page (poster_page.html)
python3 - <<'PY'
from PIL import Image
for row in "ABCD":
    for column in "1234":
        small = Image.open(f"sheets/sheet-{row}{column}.png").convert("RGB").resize((1320, 1020), Image.LANCZOS)
        small.quantize(96, dither=Image.Dither.NONE).save(f"web/sheet-{row}{column}.png", optimize=True)
PY
