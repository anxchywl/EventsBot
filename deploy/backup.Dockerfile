FROM postgres:16-alpine

RUN apk add --no-cache age aws-cli python3
COPY backup.sh offsite_backup.py /usr/local/bin/

ENTRYPOINT ["/usr/local/bin/backup.sh"]
