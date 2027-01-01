import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
from PIL import Image
from domain import parse_event, analyze_media, MAX_EVENT_BYTES

class EventTests(unittest.TestCase):
    def setUp(self):
        self.event=str(uuid4()); self.media=str(uuid4())
    def pack(self,**kwargs):
        return json.dumps({'event_id':self.event,**kwargs}).encode()
    def test_strip_unexpected_fields(self):
        value=parse_event(self.pack(type='post.created',post_id=42,private='stripped'))
        self.assertEqual(value,{'event_id':self.event,'type':'post.created','post_id':42})
    def test_invalid_post_ids(self):
        for n in (False,0,-1,'1',2**63):
            with self.subTest(n=n),self.assertRaises(ValueError):
                parse_event(self.pack(type='post.created',post_id=n))
    def test_all_post_events(self):
        for event_type in ('post.created','post.updated','post.deleted'):
            self.assertEqual(parse_event(self.pack(type=event_type,post_id=123))['type'],event_type)
    def test_oversized_unknown_or_nonobject(self):
        for val in (b'x'*(MAX_EVENT_BYTES+1), b'[]', b'null',self.pack(type='other')):
            with self.assertRaises((ValueError,TypeError)):
                parse_event(val)
    def test_invalid_media_paths(self):
        for name in ('../../a.jpg','/etc/passwd',f'{self.media}.png',f'{uuid4()}.jpg'):
            with self.assertRaises(ValueError):
                parse_event(self.pack(type='media.uploaded',media_id=self.media,relative_path=name))
    def test_video_event_and_poster_analysis(self):
        payload=parse_event(self.pack(type='media.uploaded',media_id=self.media,relative_path=f'{self.media}.mp4',kind='video',storage_id='archive',private='discard'))
        self.assertEqual(payload['kind'],'video');self.assertEqual(payload['storage_id'],'archive');self.assertNotIn('private',payload)
        with TemporaryDirectory() as folder:
            poster=Path(folder)/f'{self.media}-preview.jpg';Image.new('RGB',(16,12),(30,60,90)).save(poster)
            result=analyze_media(Path(folder),payload,kind='video')
            self.assertEqual(result['analysis_source'],'video_poster');self.assertEqual((result['width'],result['height']),(16,12))
        for fields in [dict(kind='video',relative_path=f'{self.media}.jpg'),dict(kind='image',relative_path=f'{self.media}.mp4'),dict(kind='video',relative_path=f'{self.media}.mp4',storage_id='../escape')]:
            with self.assertRaises(ValueError):parse_event(self.pack(type='media.uploaded',media_id=self.media,**fields))
    def test_real_jpeg_analysis(self):
        payload=parse_event(self.pack(type='media.uploaded',media_id=self.media,relative_path=f'{self.media}.jpg'))
        with TemporaryDirectory() as folder:
            file=Path(folder)/payload['relative_path']; Image.new('RGB',(320,120),(23,97,181)).save(file,quality=95)
            result=analyze_media(Path(folder),payload)
            self.assertEqual((result['width'],result['height']),(320,120))
            self.assertTrue(all(abs(a-b)<=3 for a,b in zip(result['mean_rgb'],[23,97,181])))
            self.assertEqual(result['bytes'],file.stat().st_size)
    def test_symlink_rejected(self):
        payload=parse_event(self.pack(type='media.uploaded',media_id=self.media,relative_path=f'{self.media}.jpg'))
        with TemporaryDirectory() as folder, TemporaryDirectory() as other:
            file=Path(other)/'outside.jpg'; Image.new('RGB',(2,2)).save(file)
            (Path(folder)/payload['relative_path']).symlink_to(file)
            with self.assertRaises(ValueError): analyze_media(Path(folder),payload)
    def test_non_jpeg_rejected(self):
        payload=parse_event(self.pack(type='media.uploaded',media_id=self.media,relative_path=f'{self.media}.jpg'))
        with TemporaryDirectory() as folder:
            Image.new('RGB',(2,2)).save(Path(folder)/payload['relative_path'],format='PNG')
            with self.assertRaises(ValueError): analyze_media(Path(folder),payload)

if __name__=='__main__': unittest.main()

