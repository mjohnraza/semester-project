"""Fix the pre-existing TS syntax error in StudioPage.tsx: the string
'Scores are estimates from Apple's search endpoint...' contains a straight
apostrophe inside a single-quoted JS string, which the TypeScript compiler
rejects.  Escape it as \u2019 (right single quotation mark) for JS-safe
string content.

This is a pre-existing bug in the repo's StudioPage.tsx (line 171), not
introduced by the Webz changes.  The primary fix is the Webz integration;
this only unblocks the frontend build.
"""

from pathlib import Path

PATH = Path("src/pages/StudioPage.tsx")
TEXT = PATH.read_text(encoding="utf-8")

OLD = "'Scores are estimates from Apple's search endpoint; Apple does not publish search volume.'"
NEW = "'Scores are estimates from Apple\\u2019s search endpoint; Apple does not publish search volume.'"

if OLD not in TEXT:
    raise SystemExit("pattern not found")

PATH.write_text(TEXT.replace(OLD, NEW), encoding="utf-8")
print("escaped the Apple apostrophe")
