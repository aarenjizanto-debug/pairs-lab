#!/bin/sh
# Runs every test file side by side, then prints each result and the total.
cd "$(dirname "$0")" || exit 1
OUT=$(mktemp -d "${TMPDIR:-/tmp}/pairs-tests.XXXXXX") || exit 1
FILES=${*:-$(ls tests/test_*.py)}
for f in $FILES; do
  .venv/bin/python -m pytest -q --tb=short -p no:cacheprovider "$f" >"$OUT/$(basename "$f").txt" 2>&1 &
done
wait
cat "$OUT"/*.txt | grep -v -E '^\.+ +\[' | grep -v '^$'
echo "----"
cat "$OUT"/*.txt | awk '/ (passed|failed|error)/{for(i=2;i<=NF;i++){if($i~/^passed/)p+=$(i-1);if($i~/^failed/)f+=$(i-1);if($i~/^error/)e+=$(i-1)}}END{printf "TOTAL: %d passed, %d failed, %d errors\n",p,f,e; exit (f+e>0 || p==0)}'
