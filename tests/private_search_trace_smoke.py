#!/usr/bin/env python3
"""Separate trace privacy validation, after actual browser and API smoke tests."""
import json
import time
from pathlib import Path
from integration_smoke import request
from message_search_smoke import check_trace

fixture=json.loads(Path('/tmp/instamaps-social-ci-fixture.json').read_text())
time.sleep(3)
token=request('/api/v1/auth/login','POST',{'email':fixture['owner_email'],'password':fixture['password']})['access_token']
marker=fixture['search_trace_marker']
check_trace(f"/api/v1/conversations/{int(fixture['conversation_id'])}/messages/search",token,{'q':marker},marker)
print('PASS: private message query absent from actual sampled normalized Tempo trace')
