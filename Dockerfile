# Vercel 대신 EC2 등 일반 서버에 올릴 때 사용
FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY . .
RUN useradd --create-home appuser && chown -R appuser /srv
USER appuser

EXPOSE 8000
# 컨테이너가 뜰 때 스키마를 최신으로 맞추고 서버를 시작한다
CMD ["sh", "-c", "flask --app app db upgrade && gunicorn -w 2 -b 0.0.0.0:8000 app:app"]
