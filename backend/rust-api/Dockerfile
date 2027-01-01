FROM rust:1.90-bookworm AS build
WORKDIR /src
COPY . .
RUN cargo test --release --locked --jobs 2 --bin instamaps-api && cargo build --release --locked --jobs 2 --bin instamaps-api
FROM debian:bookworm-slim
RUN apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends ca-certificates curl ffmpeg && rm -rf /var/lib/apt/lists/* \
 && groupadd -g 10001 app && useradd --no-log-init -u 10001 -g app app && mkdir -p /data/media && chown -R app:app /data
COPY --from=build /src/target/release/instamaps-api /usr/local/bin/instamaps-api
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/instamaps-api"]
