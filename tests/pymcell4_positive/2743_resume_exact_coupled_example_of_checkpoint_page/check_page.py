#!/usr/bin/env python3

# Checks that the code blocks of the section "Example: a coupled simulation" of mcell's page
# libmcell/documentation/features/checkpoint_and_resume.rst equal this test's copies in example/:
# its two Python blocks model.py and customization.py, and its text blocks with the lines that
# 'python3 model.py 13' and the resume print, prints_stopped.txt and prints_resumed.txt. Run it after
# each change of that section or of the copies; the tester doesn't run it.
#
# Usage: check_page.py <checkpoint_and_resume.rst>
# Prints each block's result and exits with 1 when a block differs.

import sys
import os
import re
import difflib

TITLE = 'Example: a coupled simulation'
EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'example')


def code_blocks(lines):
    # (language, content) of each code block, in order; its content is indented by 3 spaces
    res = []
    i = 0
    while i < len(lines):
        m = re.match(r'\.\. code-block:: (\w+)$', lines[i])
        i += 1
        if not m:
            continue
        body = []
        while i < len(lines) and (lines[i].startswith('   ') or lines[i] == ''):
            body.append(lines[i][3:])
            i += 1
        while body and body[0] == '':
            body.pop(0)
        while body and body[-1] == '':
            body.pop()
        res.append((m.group(1), '\n'.join(body) + '\n'))
    return res


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('Usage: check_page.py <checkpoint_and_resume.rst>')
    with open(sys.argv[1]) as f:
        lines = f.read().splitlines()
    start = [i for i in range(len(lines) - 1) if lines[i] == TITLE and re.fullmatch('#+', lines[i + 1])]
    if len(start) != 1:
        sys.exit('The page has ' + str(len(start)) + ' sections "' + TITLE + '"')
    # the section ends at the next title, a line underlined with '#'
    end = next((i for i in range(start[0] + 2, len(lines) - 1)
                if lines[i] and re.fullmatch('#+', lines[i + 1])), len(lines))
    blocks = code_blocks(lines[start[0]:end])

    python = [c for l, c in blocks if l == 'python']
    text = [c for l, c in blocks if l == 'text']
    if len(python) != 2 or len(text) != 3:
        sys.exit('The section has ' + str(len(python)) + ' Python blocks and ' + str(len(text)) +
                 ' text blocks, expected 2 and 3')
    # the text blocks: the commands, then the lines of 'python3 model.py 13' and of the resume
    pairs = [('model.py', python[0]), ('customization.py', python[1]),
             ('prints_stopped.txt', text[1]), ('prints_resumed.txt', text[2])]

    ok = True
    for name, block in pairs:
        with open(os.path.join(EXAMPLE, name)) as f:
            copy = f.read()
        if block == copy:
            print(name + ': equal')
        else:
            ok = False
            print(name + ': DIFFERS')
            sys.stdout.writelines(difflib.unified_diff(
                copy.splitlines(True), block.splitlines(True), 'example/' + name, 'the page'))
    sys.exit(0 if ok else 1)
