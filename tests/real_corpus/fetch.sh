#!/usr/bin/env bash
# Rebuild the real-PDF evaluation corpus (open-access arXiv papers) into $1. ~140 MB.
set -eu
D="${1:?usage: fetch.sh <empty folder>}"; mkdir -p "$D"; cd "$D"
for id in 1706.03762 1810.04805 1907.11692 1906.08237 1909.11942 1910.10683 2003.10555 1910.01108 \
          1512.03385 1608.06993 1905.11946 2010.11929 1602.03837 1910.11333 1706.03762v1 1901.08746 \
          1904.03323 2005.14165 2103.14030; do
  curl -sSL -A "citegraph-test/0.1" -o "$(echo "$id" | tr '.' '_').pdf" "https://arxiv.org/pdf/$id"; sleep 2
done
cp 1810_04805.pdf "bert copy.pdf"                                   # byte-identical duplicate
printf '<!DOCTYPE html><html>not a pdf</html>' > PMC7647141.pdf       # HTML saved as .pdf
printf '<!DOCTYPE html><html>not a pdf</html>' > PMC9250736.pdf
python3 - "$D" <<'PY'
import sys, pymupdf
src = pymupdf.open(f"{sys.argv[1]}/1602_03837.pdf"); out = pymupdf.open()
for p in src:
    np_ = out.new_page(width=p.rect.width, height=p.rect.height); np_.insert_image(np_.rect, pixmap=p.get_pixmap(dpi=150))
out.save(f"{sys.argv[1]}/scan_of_ligo.pdf")                         # image-only copy
PY
