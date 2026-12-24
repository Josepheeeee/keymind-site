#!/bin/zsh
cd "$(dirname "$0")/../../.." || exit 1
python=.local/experiments/E18/env/bin/python
[[ -x "$python" ]] || python=python3
"$python" docs/experiments/E18/record.py --open
