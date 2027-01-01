"""Actual local JPEG/MP4 transforms with synthetic sources and storage guardrails."""
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4
import subprocess
import json
from PIL import Image
from media_processor import normalize,InvalidMedia,raw_key,file_digest,processing_slot,MediaBusy
from media_storage import valid_key,valid_raw_key,materialize_media,put_media_file,delete_media_key
from domain import parse_event

class MediaProcessorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.output=self.root/'output';self.output.mkdir()
    def tearDown(self):
        self.temp.cleanup()
    def test_photo_reencodes_and_strips_private_metadata(self):
        source=self.root/'input'
        image=Image.new('RGB',(800,600),(24,65,123))
        image.save(source,format='JPEG',exif=b'Exif\x00\x00private-test-marker')
        info=normalize(source,self.output)
        self.assertEqual(info,{'kind':'image','mime_type':'image/jpeg','width':800,'height':600,'duration_ms':None,'projection':'flat'})
        for name in ('full.jpg','preview.jpg','thumb.jpg'):
            data=(self.output/name).read_bytes()
            self.assertTrue(data.startswith(b'\xff\xd8'))
            self.assertNotIn(b'private-test-marker',data)
            with Image.open(self.output/name) as rendered:self.assertFalse(rendered.getexif())
    def test_panorama_explicit_verified_ratio_preserves_full_resolution(self):
        source=self.root/'input'
        Image.new('RGB',(8192,4096),(65,111,135)).save(source,format='JPEG',quality=90)
        info=normalize(source,self.output,'equirectangular')
        self.assertEqual((info['width'],info['height'],info['projection']),(8192,4096,'equirectangular'))
        for name,expected in [('full.jpg',(8192,4096)),('preview.jpg',(1280,640)),('thumb.jpg',(400,200))]:
            with Image.open(self.output/name) as image:self.assertEqual(image.size,expected)
    def test_wide_photo_not_inferred_and_wrong_ratio_is_rejected(self):
        source=self.root/'input'
        Image.new('RGB',(640,320)).save(source,format='PNG');self.assertEqual(normalize(source,self.output)['projection'],'flat')
        Image.new('RGB',(640,480)).save(source,format='PNG')
        with self.assertRaises(InvalidMedia):normalize(source,self.output,'equirectangular')
    def test_actual_video_normalization_and_poster(self):
        source=self.root/'input'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=128x96:rate=15','-t','1','-c:v','libx264','-pix_fmt','yuv420p',
                       '-metadata','title=instamaps-private-marker','-f','mp4',str(source)],check=True,timeout=20)
        info=normalize(source,self.output)
        self.assertEqual((info['kind'],info['width'],info['height'],info['projection']),('video',128,96,'flat'))
        self.assertTrue(900<=info['duration_ms']<=1200)
        data=(self.output/'full.mp4').read_bytes();self.assertEqual(data[4:8],b'ftyp');self.assertNotIn(b'instamaps-private-marker',data)
        for key in ('preview.jpg','thumb.jpg'):
            with Image.open(self.output/key) as image:self.assertEqual(image.format,'JPEG')
        with self.assertRaises(InvalidMedia):normalize(source,self.output,'equirectangular')
    def test_malformed_and_storage_boundaries(self):
        source=self.root/'input';source.write_bytes(b'not an image')
        with self.assertRaises(InvalidMedia):normalize(source,self.output)
        id=str(uuid4());raw=self.root/raw_key(id);raw.write_bytes(b'private')
        self.assertTrue(valid_raw_key(raw.name));self.assertFalse(valid_key(raw.name))
        with self.assertRaises(ValueError):
            with materialize_media('local',raw.name,self.root):pass
        with materialize_media('local',raw.name,self.root,raw=True) as staged:self.assertEqual(file_digest(staged),file_digest(raw))
        derivative=self.root/'actual';derivative.write_bytes(b'normalized')
        key=id+'.jpg';put_media_file('local',key,derivative,self.root)
        self.assertEqual((self.root/key).read_bytes(),b'normalized')
        with self.assertRaises(ValueError):put_media_file('local',raw.name,derivative,self.root)
        delete_media_key('local',raw.name,self.root,raw=True);delete_media_key('local',raw.name,self.root,raw=True)
        self.assertFalse(raw.exists())
    def test_event_has_no_raw_location_and_admission_is_bounded(self):
        event,job=str(uuid4()),str(uuid4())
        payload=parse_event(json.dumps({'type':'media.process_requested','event_id':event,'job_id':job,'secret':'strip','url':'strip'}).encode())
        self.assertEqual(payload,{'type':'media.process_requested','event_id':event,'job_id':job})
        with processing_slot():
            with self.assertRaises(MediaBusy):
                with processing_slot():pass
        with processing_slot():pass

if __name__=='__main__':unittest.main()
