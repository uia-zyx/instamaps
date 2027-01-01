import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
from media_storage import materialize_media,valid_key,StorageUnavailable


class FakeS3:
    def __init__(self,data,length=None):self.data=data;self.length=len(data) if length is None else length;self.calls=[]
    def get_object(self,**kwargs):
        self.calls.append(kwargs)
        return {'Body':io.BytesIO(self.data),'ContentLength':self.length}


class StorageTests(unittest.TestCase):
    def setUp(self):self.key=f'{uuid4()}-preview.jpg'
    def test_local_and_invalid_paths(self):
        with TemporaryDirectory() as d:
            path=Path(d)/self.key;path.write_bytes(b'local')
            with materialize_media('local',self.key,local_dir=d) as result:self.assertEqual(result.read_bytes(),b'local')
            path.unlink();path.symlink_to('/etc/passwd')
            with self.assertRaises(ValueError):
                with materialize_media('local',self.key,local_dir=d):pass
        for bad in ['../bad.jpg','https://invalid','',self.key.upper()]:
            self.assertFalse(valid_key(bad))
    def test_remote_download_is_private_and_cleaned(self):
        remote=FakeS3(b'remote content')
        with patch('media_storage._client',return_value=(remote,'private-bucket')):
            with materialize_media('archive',self.key) as path:
                self.assertEqual(path.read_bytes(),b'remote content')
                self.assertEqual(remote.calls,[{'Bucket':'private-bucket','Key':self.key}])
            self.assertFalse(path.exists())
    def test_remote_short_read_rejected(self):
        with patch('media_storage._client',return_value=(FakeS3(b'bad',8),'private')):
            with self.assertRaises(StorageUnavailable):
                with materialize_media('archive',self.key):pass
    def test_remote_oversize_rejected_before_yield(self):
        with patch('media_storage._client',return_value=(FakeS3(b'bad',10**10),'private')):
            with self.assertRaises(ValueError):
                with materialize_media('archive',self.key):pass

if __name__=='__main__':unittest.main()
