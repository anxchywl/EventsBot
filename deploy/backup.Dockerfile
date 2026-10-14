FROM postgres:16-alpine

RUN apk add --no-cache age aws-cli
COPY backup.sh /usr/local/bin/backup.sh

ENTRYPOINT ["/usr/local/bin/backup.sh"]
