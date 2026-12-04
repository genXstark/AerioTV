"""Apply the review brand to an isolated iOS checkout before building."""
import json
from pathlib import Path
import struct
import subprocess
import sys


def prepare(root, artwork):
    assets = root / 'SupportingFiles/Assets.xcassets'
    for name in ('AerioLogo.imageset', 'AppIcon.appiconset'):
        group = assets / name
        files = {item['filename'] for item in json.loads((group / 'Contents.json').read_text())['images']}
        for filename in sorted(files):
            target = group / filename
            width, height = struct.unpack('>II', target.read_bytes()[16:24])
            if sys.platform == 'darwin':
                subprocess.run(['sips', '-z', str(height), str(width), str(artwork), '--out', str(target)],
                               check=True, stdout=subprocess.DEVNULL)
            else:
                from PIL import Image
                with Image.open(artwork) as image:
                    image.convert('RGB').resize((width, height), Image.Resampling.LANCZOS).save(target)
    replacements = {
        'Aerio.xcodeproj/project.pbxproj': {'INFOPLIST_KEY_CFBundleDisplayName = AerioTV;': 'INFOPLIST_KEY_CFBundleDisplayName = "Wolves TV";', 'DEVELOPMENT_TEAM = 47DTJ3Q67T;':'DEVELOPMENT_TEAM = "";'},
        'Config/Aerio.xcconfig': {'BUNDLE_ID_PREFIX = app.molinete':'BUNDLE_ID_PREFIX = com.wolvestv.review', 'DEVELOPMENT_TEAM = 47DTJ3Q67T':'DEVELOPMENT_TEAM ='},
        'SupportingFiles/Aerio.entitlements': {'app.molinete.aerio':'com.wolvestv.review.aerio'},
        'project.yml': {'CFBundleDisplayName: AerioTV':'CFBundleDisplayName: Wolves TV', 'CFBundleIdentifier: app.molinete.aerio':'CFBundleIdentifier: com.wolvestv.review.aerio'},
    }
    for filename, pairs in replacements.items():
        path = root / filename
        text = path.read_text()
        for old, new in pairs.items():
            if old not in text and new not in text:
                raise RuntimeError('Unexpected review project setting in '+filename)
            text = text.replace(old, new)
        path.write_text(text)


if __name__ == '__main__':
    prepare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
