#!/usr/bin/env python3
"""Generate private development credentials; do not overwrite existing configuration."""
from pathlib import Path
import os,secrets
root=Path(__file__).resolve().parent.parent
path=root/'.env.media'
try:
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
except FileExistsError:
    print('.env.media already exists; left unchanged.')
else:
    with os.fdopen(fd,'w') as f:
        f.write('MEDIA_DEV_ACCESS_KEY='+secrets.token_hex(12)+'\nMEDIA_DEV_SECRET_KEY='+secrets.token_hex(24)+'\n')
    print('Created .env.media with random local development credentials.')
