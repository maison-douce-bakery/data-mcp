FROM bytebase/dbhub:1.4.0@sha256:0b59507c5cef0a30eec6408e1a1713a4b7cc24c7f950bdea705a07451070e1cc

COPY dbhub.toml /etc/dbhub/dbhub.toml

CMD ["--transport", "http", "--port", "8080", "--config", "/etc/dbhub/dbhub.toml"]
