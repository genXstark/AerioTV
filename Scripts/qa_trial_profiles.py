"""Open short-lived device test fixtures from GitHub Actions repository secrets."""
import base64
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import quote

def read_profiles():
    encrypted = base64.b64decode(os.environ.pop('QA_TRIAL_FIXTURE'),validate=True)
    openssl = Path('/opt/homebrew/opt/openssl@3/bin/openssl')
    result = subprocess.run([str(openssl) if openssl.is_file() else 'openssl','enc','-d','-aes-256-cbc',
        '-pbkdf2','-iter','100000','-pass','env:QA_SITE_KEY'],input=encrypted,capture_output=True,check=True)
    profiles=json.loads(result.stdout)
    expected={'TREX':'https://5.wolvestv.com','DINO':'https://4.wolvestv.com'}
    if len(profiles)!=2 or {p['name']:p['base'] for p in profiles}!=expected:
        raise ValueError('Invalid device test profiles')
    return {p['name']:p for p in profiles}

def playback_cases(profile):
    base=profile['base']
    user=quote(profile['user'],safe='')
    password=quote(profile['password'],safe='')
    return [{'url':f'{base}/{kind}/{user}/{password}/{profile[field]}.{extension}','live':kind=='live'}
        for kind,field,extension in [('live','channel','m3u8'),('movie','movie_id',profile['movie_ext']),
            ('series','episode_id',profile['episode_ext'])]]
