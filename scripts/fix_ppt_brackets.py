"""Convert double-bracket card() bodies to single-bracket card() bodies."""
import re
import py_compile

p = 'scripts/build_ppt.py'
s = open(p, encoding='utf-8').read()

# card() bodies are lists of dict-lines: [ {dict}, ... ].
# The file currently uses double-bracket [[ ... ]] which over-opens the list.
# This regex replaces the leading [[ + {runs pattern with single bracket.

pattern = re.compile(r'(\s*)\[\[({"runs":\[\{"text":)')

count = 0


def repl(m):
    global count
    count += 1
    return m.group(1) + '{"runs":[{' + m.group(2)[len('[[{'):  # noqa: E231


s2 = pattern.sub(repl, s)
print('replacements:', count)

open(p, 'w', encoding='utf-8').write(s2)

try:
    py_compile.compile(p, doraise=True)
    print('compiles OK')
except py_compile.PyCompileError as e:
    print('ERROR:', e)
