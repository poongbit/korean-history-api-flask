# Vercel과 gunicorn이 찾는 진입점. 로컬 실행: flask --app app run --debug
from khapi import create_app

app = create_app()
