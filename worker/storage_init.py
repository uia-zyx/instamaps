"""One-shot provisioning of a private development bucket; never public policies."""
import os
import time
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


def main():
    key=os.environ.get('MEDIA_DEV_ACCESS_KEY'); secret=os.environ.get('MEDIA_DEV_SECRET_KEY')
    if not key or not secret:
        raise SystemExit('Run python infra/setup-media-store.py first')
    endpoint=os.getenv('MEDIA_DEV_S3_ENDPOINT','http://minio:9000')
    if endpoint not in ('http://minio:9000','http://s3-test:8333'):
        raise SystemExit('Invalid development object store endpoint')
    client=boto3.client('s3',endpoint_url=endpoint,region_name='us-east-1',aws_access_key_id=key,aws_secret_access_key=secret,config=Config(signature_version='s3v4',s3={'addressing_style':'path'},connect_timeout=3,read_timeout=5,retries={'max_attempts':0}))
    for _ in range(40):
        try:
            client.list_buckets()
            break
        except Exception:
            time.sleep(2)
    else:
        raise SystemExit('Development object store did not become ready')
    bucket='instamaps-media'
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as exc:
        if str(exc.response.get('Error',{}).get('Code')) not in ('404','NoSuchBucket','NotFound'):
            raise SystemExit('Cannot access development media bucket') from None
        try:
            client.create_bucket(Bucket=bucket)
        except Exception:
            raise SystemExit('Cannot create development media bucket') from None
    # Never make media public. If a previously provisioned bucket has a custom policy,
    # require the operator to review it rather than silently accepting or replacing it.
    try:
        client.get_bucket_policy(Bucket=bucket)
    except ClientError as exc:
        if str(exc.response.get('Error',{}).get('Code')) not in ('NoSuchBucketPolicy','404','NotFound'):
            raise SystemExit('Cannot verify private development bucket policy') from None
    else:
        raise SystemExit('Development bucket has an existing policy; review it before use')
    print('Private development media bucket ready')

if __name__=='__main__':main()
