FROM bytebase/dbhub:2.1.0@sha256:71e33fd6967072b63095e61e8b2108ce0cf80314cf5312374413081f8b760f9d

COPY dbhub.toml /etc/dbhub/dbhub.toml

CMD ["--transport", "http", "--port", "8080", "--config", "/etc/dbhub/dbhub.toml"]
