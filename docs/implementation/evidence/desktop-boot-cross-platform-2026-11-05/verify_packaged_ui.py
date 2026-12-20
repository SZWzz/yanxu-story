"""Check real ASAR and macOS native icon bytes in every downloaded ZIP."""
from pathlib import Path
import hashlib
import json
import plistlib
import posixpath
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[4]
EVIDENCE = Path(__file__).resolve().parent


def main():
    packages = Path(sys.argv[1]).resolve()
    source = Path(sys.argv[2]).resolve()
    results = []
    for manifest in sorted(packages.rglob('artifact-manifest.json')):
        data = json.loads(manifest.read_text(encoding='utf-8'))
        zips = [v for v in data['artifacts'] if v['file'].endswith('.zip')]
        assert len(zips) == 1
        package = manifest.parent.joinpath(*Path(zips[0]['file']).parts[3:])
        with zipfile.ZipFile(package) as archive:
            names = {posixpath.normpath(n.replace('\\', '/')): n for n in archive.namelist()}
            candidates = [n for n in names if n == 'resources/app.asar' or n.endswith('/resources/app.asar') or n.endswith('/Resources/app.asar')]
            assert len(candidates) == 1
            with tempfile.TemporaryDirectory(prefix='yanxu-ui-asar-') as temp:
                actual = Path(temp) / 'app.asar'
                actual.write_bytes(archive.read(names[candidates[0]]))
                completed = subprocess.run(
                    ['node', str(EVIDENCE / 'verify_asar_ui.cjs'), str(actual), str(source), data['platform']],
                    cwd=ROOT, capture_output=True, encoding='utf-8', check=True,
                )
                result = json.loads(completed.stdout)
            if data['platform'] == 'darwin':
                app_root = candidates[0].split('/Contents/')[0]
                info = plistlib.loads(archive.read(names[app_root + '/Contents/Info.plist']))
                icon = archive.read(names[app_root + '/Contents/Resources/' + info['CFBundleIconFile']])
                assert icon == (source / 'desktop/assets/icon.icns').read_bytes()
                result['native_icns_sha256'] = hashlib.sha256(icon).hexdigest()
            result.update(platform=data['platform'], arch=data['arch'])
            results.append(result)
    assert len(results) == 4
    output = {'ok': True, 'targets': results, 'source': 'frozen d145b25f snapshot'}
    (EVIDENCE / 'packaged-ui-validation.json').write_text(json.dumps(output, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
