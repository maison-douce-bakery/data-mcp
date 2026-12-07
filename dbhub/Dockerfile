FROM bytebase/dbhub:1.7.1@sha256:2f2485951f16bea2cf090f7c80f9fd266af3531ad5011ef99d390e23dcfd9aae

COPY dbhub.toml /etc/dbhub/dbhub.toml

CMD ["--transport", "http", "--port", "8080", "--config", "/etc/dbhub/dbhub.toml"]
