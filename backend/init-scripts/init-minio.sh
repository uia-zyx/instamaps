#!/bin/sh
set -e

echo "Waiting for MinIO service to be fully available..."
for i in {1..30}; do
    if curl -f http://minio:9000/minio/health/live >/dev/null 2>&1; then
        echo "MinIO service is available"
        break
    fi
    echo "Waiting for MinIO... ($i/30)"
    sleep 2
done

# Check if MinIO is still unavailable after retries
if ! curl -f http://minio:9000/minio/health/live >/dev/null 2>&1; then
    echo "Error: MinIO service is not available after 60 seconds"
    exit 1
fi

echo "Setting up MinIO alias..."
mc config host add myminio http://minio:9000 instamap_admin strong_password_123 || {
    echo "Failed to add MinIO alias"
    exit 1
}

echo "Creating bucket 'images'..."
mc mb myminio/images --ignore-existing

echo "Setting public access policy for bucket 'images'..."
cat > /tmp/policy.json << EOF
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": {"AWS": ["*"]},
            "Action": [
                "s3:GetBucketLocation",
                "s3:ListBucket",
                "s3:ListBucketMultipartUploads"
            ],
            "Resource": ["arn:aws:s3:::images"]
        },
        {
            "Effect": "Allow",
            "Principal": {"AWS": ["*"]},
            "Action": [
                "s3:GetObject",
                "s3:PutObject",
                "s3:DeleteObject",
                "s3:ListMultipartUploadParts",
                "s3:AbortMultipartUpload"
            ],
            "Resource": ["arn:aws:s3:::images/*"]
        }
    ]
}
EOF

mc policy set-json /tmp/policy.json myminio/images || {
    echo "Failed to set bucket policy"
    exit 1
}

echo "MinIO configuration completed successfully"