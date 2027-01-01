#!/usr/bin/env python3
"""Create a fresh local .env, never replacing an existing configuration."""
from pathlib import Path
import os
import secrets

root = Path(__file__).resolve().parent.parent
path = root / '.env'
values = {'POSTGRES_PASSWORD':secrets.token_hex(24),'JWT_SECRET':secrets.token_hex(48),
          'PG_MONITOR_PASSWORD':secrets.token_hex(24),'GRAFANA_ADMIN_PASSWORD':secrets.token_hex(24),
          'APP_PORT':'8080','PROMETHEUS_PORT':'9090','GRAFANA_PORT':'3000','CELERY_CONCURRENCY':'2','RUST_LOG':'info'}
try:
    fd=os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    print('.env already exists; left unchanged. Check required fields against .env.example.')
else:
    with os.fdopen(fd,'w') as stream:
        stream.write('# Local development. Never commit or share this file.\n')
        stream.writelines(f'{key}={value}\n' for key,value in values.items())
    print('Created .env with random local credentials.')
