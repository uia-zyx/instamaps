FROM minio/mc:latest

# Copy initialization script
COPY init-minio.sh /usr/local/bin/init-minio.sh
RUN chmod +x /usr/local/bin/init-minio.sh

# Set entrypoint
ENTRYPOINT ["/usr/local/bin/init-minio.sh"]