#!/bin/bash
# 맥·리눅스: bash mac.sh install | plan | login | auto | status | run
cd "$(dirname "$0")" || exit 1
[ -f trader/app.py ] || cd ..
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
if ! command -v uv >/dev/null; then
  if command -v brew >/dev/null; then brew install uv; else echo "uv 가 없습니다. https://docs.astral.sh/uv/ 안내대로 설치한 뒤 다시 실행하세요."; exit 1; fi
fi
RUN="uv run --no-project --python 3.13 --with kwcli==1.0.3"
case "$1" in
  install) $RUN python -c "import kiwoom, sys; print('준비 끝 - 파이썬', sys.version.split()[0])" ;;
  login) $RUN kiwoomcli setup ;;
  plan) $RUN python -m trader plan --cash "${2:-10000000}" ;;
  auto|status|run) $RUN python -m trader "$1" ;;
  *) echo "사용법: bash mac.sh install | plan | login | auto | status | run" ;;
esac
