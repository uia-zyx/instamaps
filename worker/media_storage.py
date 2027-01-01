"""Private multi-store media materialization for background jobs.

Store identity must come from the authoritative media DB row, never event payload.
Only canonical generated filenames are accepted; no presigned/public object URL.
"""
from contextlib import contextmanager
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from uuid import UUID

MAX_MEDIA_BYTES = 512 * 1024 * 1024
_STORE_ID = re.compile(r"[a-z0-9_-]{1,32}\Z", re.ASCII)
_ENV = re.compile(r"MEDIA_[A-Z0-9_]{1,122}\Z", re.ASCII)
_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]\Z", re.ASCII)


class StorageUnavailable(RuntimeError):
    """Temporary storage failure, bounded safe message for retries."""


def valid_key(key):
    if not isinstance(key, str):
        return False
    for suffix in ('-preview.jpg', '-thumb.jpg', '.jpg', '.mp4'):
        if key.endswith(suffix):
            stem = key[:-len(suffix)]
            try:
                return str(UUID(stem)) == stem
            except (ValueError, AttributeError):
                return False
    return False


def valid_raw_key(key):
    if not isinstance(key,str) or not key.endswith('-raw.upload'):
        return False
    stem=key[:-len('-raw.upload')]
    try:
        return str(UUID(stem))==stem
    except (ValueError,AttributeError):
        return False


def _get_credential(name):
    if not isinstance(name, str) or not _ENV.fullmatch(name):
        raise StorageUnavailable('invalid media storage configuration')
    value = os.getenv(name, '')
    if not value or len(value) > 8192:
        raise StorageUnavailable('invalid media storage configuration')
    return value


@lru_cache(maxsize=1)
def _configuration():
    try:
        raw = os.getenv('MEDIA_STORES_JSON') or '{}'
        if len(raw.encode()) > 32768:
            raise ValueError()
        values = json.loads(raw)
        if not isinstance(values, dict) or len(values)>16 or 'local' in values:
            raise ValueError()
        for name, cfg in values.items():
            if not _STORE_ID.fullmatch(name) or not isinstance(cfg, dict):
                raise ValueError()
            if set(cfg)-{'endpoint','bucket','region','access_key_env','secret_key_env','token_env','allow_http','virtual_hosted_style'}:
                raise ValueError()
            if any(not isinstance(cfg.get(k),str) for k in ('endpoint','bucket','region','access_key_env','secret_key_env')):
                raise ValueError()
            if any(k in cfg and not isinstance(cfg[k],bool) for k in ('allow_http','virtual_hosted_style')):
                raise ValueError()
            u = urlsplit(cfg['endpoint'])
            if not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment or u.path not in ('','/') or (u.scheme!='https' and not (u.scheme=='http' and cfg.get('allow_http') is True)):
                raise ValueError()
            if not _BUCKET.fullmatch(cfg['bucket']) or '..' in cfg['bucket'] or not _STORE_ID.fullmatch(cfg['region']):
                raise ValueError()
            if cfg.get('token_env') is not None and not isinstance(cfg['token_env'],str):
                raise ValueError()
        return values
    except (ValueError,TypeError,AttributeError):
        raise StorageUnavailable('invalid media storage configuration') from None


@lru_cache(maxsize=16)
def _client(store_id):
    cfg = _configuration().get(store_id)
    if not cfg:
        raise StorageUnavailable('media store not configured')
    try:
        import boto3
        from botocore.config import Config
        client = boto3.client('s3', endpoint_url=cfg['endpoint'], region_name=cfg['region'],
              aws_access_key_id=_get_credential(cfg['access_key_env']),
              aws_secret_access_key=_get_credential(cfg['secret_key_env']),
              aws_session_token=_get_credential(cfg['token_env']) if cfg.get('token_env') else None,
              config=Config(signature_version='s3v4', connect_timeout=5, read_timeout=30,
                   retries={'max_attempts':2,'mode':'standard'}, max_pool_connections=4,
                   s3={'addressing_style':'virtual' if cfg.get('virtual_hosted_style') else 'path'}))
        return client,cfg['bucket']
    except Exception:
        raise StorageUnavailable('media store unavailable') from None


@contextmanager
def materialize_media(store_id, key, local_dir=None, *, raw=False):
    """Yield a verified local Path; remote copy is cleaned even when job fails."""
    if not (valid_raw_key(key) if raw else valid_key(key)) or not isinstance(store_id,str) or not _STORE_ID.fullmatch(store_id):
        raise ValueError('invalid media key or store')
    max_bytes=64*1024*1024 if raw else MAX_MEDIA_BYTES
    if store_id == 'local':
        path = Path(local_dir or os.getenv('MEDIA_DIR','/data/media')) / key
        if path.is_symlink():
            raise ValueError('unsafe media file')
        if not path.is_file():
            raise FileNotFoundError('media not found')
        if not 0 < path.stat().st_size <= max_bytes:
            raise ValueError('invalid media size')
        yield path
        return
    client,bucket = _client(store_id)
    # A private per-job directory, no remote path components or stored credentials.
    with tempfile.TemporaryDirectory(prefix='instamaps-media-') as tmp:
        path = Path(tmp)/key
        body = None
        try:
            response=client.get_object(Bucket=bucket,Key=key)
            body=response['Body']
            length=int(response['ContentLength'])
            if not 0 < length <= max_bytes:
                raise ValueError('invalid media size')
            count=0
            with path.open('xb') as f:
                while block:=body.read(min(1024*1024,length-count+1)):
                    count+=len(block)
                    if count>length or count>max_bytes:
                        raise ValueError('invalid media size')
                    f.write(block)
            if count!=length:
                raise StorageUnavailable('incomplete media download')
        except ValueError:
            raise
        except Exception as exc:
            status=getattr(exc,'response',{}).get('Error',{}).get('Code')
            if status in ('NoSuchKey','404','NotFound'):
                raise FileNotFoundError('media not found') from None
            raise StorageUnavailable('media store unavailable') from None
        finally:
            if body is not None:
                body.close()
        yield path

def put_media_file(store_id,key,source,local_dir=None):
    """Atomically stage a normalized derivative in its authoritative store.
    Raw files are never accepted as derivative keys.
    """
    if not valid_key(key) or not isinstance(store_id,str) or not _STORE_ID.fullmatch(store_id):
        raise ValueError('invalid derivative key or store')
    source=Path(source)
    if source.is_symlink() or not source.is_file() or not 0<source.stat().st_size<=64*1024*1024:
        raise ValueError('invalid derivative')
    if store_id=='local':
        from shutil import copyfileobj
        from uuid import uuid4
        directory=Path(local_dir or os.environ.get('MEDIA_DIR','/data/media'))
        target=directory/key
        tmp=directory/f'.upload-{uuid4()}'
        try:
            with source.open('rb') as src,tmp.open('xb') as dst:
                copyfileobj(src,dst,1024*1024)
                dst.flush();os.fsync(dst.fileno())
            os.replace(tmp,target)
            fd=os.open(directory,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)
        return
    client,bucket=_client(store_id)
    try:
        from boto3.s3.transfer import TransferConfig
        config=TransferConfig(multipart_threshold=8*1024*1024,multipart_chunksize=8*1024*1024,max_concurrency=1,use_threads=False)
        client.upload_file(str(source),bucket,key,Config=config)
    except Exception:
        raise StorageUnavailable('media derivative upload failed') from None


def delete_media_key(store_id,key,local_dir=None,*,raw=False):
    if not (valid_raw_key(key) if raw else valid_key(key)) or not isinstance(store_id,str) or not _STORE_ID.fullmatch(store_id):
        raise ValueError('invalid media key or store')
    if store_id=='local':
        (Path(local_dir or os.environ.get('MEDIA_DIR','/data/media'))/key).unlink(missing_ok=True)
        return
    client,bucket=_client(store_id)
    try:client.delete_object(Bucket=bucket,Key=key)
    except Exception:raise StorageUnavailable('media cleanup unavailable') from None
