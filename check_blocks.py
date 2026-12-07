import re

text = open('README.md').read()
# Find all code blocks with their language specifier
pattern = re.compile(r'```(\w*)\n(.*?)```', re.DOTALL)
for i, match in enumerate(pattern.finditer(text)):
    lang = match.group(1)
    block = match.group(2)
    if 'Error:' in block:
        print(f'Block {i} (lang="{lang}"):')
        print(block[:500])
        print('---')
