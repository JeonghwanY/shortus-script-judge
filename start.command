#!/bin/bash
# 맥에서는 더블클릭, 터미널에서는 ./start.command 로 실행합니다.
cd "$(dirname "$0")" || exit 1

stop() { echo; echo "$1"; read -r -p "Enter를 누르면 닫힙니다."; exit 1; }

command -v python3 >/dev/null || stop "python3가 없습니다. https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행하세요."

if [ ! -x .venv/bin/python ]; then
  echo "처음 실행이라 필요한 패키지를 설치합니다. 1분쯤 걸립니다."
  python3 -m venv .venv || stop "가상 환경을 만들지 못했습니다."
fi
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt || stop "패키지를 설치하지 못했습니다. 인터넷 연결을 확인하세요."

if ! grep -qs '^GEMINI_API_KEY=..*' .env; then
  echo
  echo "Gemini API 키를 붙여넣고 Enter를 누르세요. 화면에는 보이지 않습니다."
  echo "(키가 없으면 그냥 Enter. 저장된 결과는 키 없이도 볼 수 있습니다.)"
  read -r -s KEY
  if [ -n "$KEY" ]; then
    (umask 077; printf 'GEMINI_API_KEY=%s\n' "$KEY" > .env)
    echo "키를 .env에 저장했습니다. 이 파일은 깃에 올라가지 않습니다."
  fi
fi

(sleep 2; command -v open >/dev/null && open "http://localhost:${PORT:-8000}") &
exec .venv/bin/python app.py
