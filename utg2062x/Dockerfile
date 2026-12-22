FROM python:3.12-slim

WORKDIR /app
COPY app ./app
RUN mkdir -p /var/log/utg2062x

EXPOSE 111/tcp 11111/tcp 8080/tcp
ENTRYPOINT ["python", "-m", "app.main", "--log-file", "/var/log/utg2062x/utg2062x.log"]
