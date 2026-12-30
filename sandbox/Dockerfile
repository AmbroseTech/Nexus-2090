FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==8.4.2 pytest-cov==6.2.1 bandit==1.8.6
COPY runner.py coverage.ini /srv/
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 SANDBOX_WORK=/work
EXPOSE 8090
HEALTHCHECK --interval=10s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8090/')"
CMD ["python", "runner.py"]
