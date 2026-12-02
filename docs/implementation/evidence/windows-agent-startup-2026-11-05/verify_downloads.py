"""Read-only checks for the downloaded Alpha packages against this source tree."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import stat
import sys
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[4]
PACKAGES = ROOT / (sys.argv[1] if len(sys.argv) > 1 else 'build/early-access-20261105/packages-windows-agent-staging')

SOURCE_ROOT = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else ROOT


def check_config(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ('api_key', 'secret_key', 'password'):
                assert not child, f'nonempty credential in packaged config: {key}'
            check_config(child)
    elif isinstance(value, list):
        for child in value:
            check_config(child)


def main():
    results = []
    sums = []
    targets = set()
    for manifest in sorted(PACKAGES.rglob('artifact-manifest.json')):
        data = json.loads(manifest.read_text(encoding='utf-8'))
        targets.add((data['platform'], data['arch']))
        for item in data['artifacts']:
            parts = PurePosixPath(item['file']).parts
            assert parts[:3] == ('desktop', 'out', 'make') and '..' not in parts
            package = manifest.parent.joinpath(*parts[3:])
            assert package.stat().st_size == item['bytes'], package
            digest = hashlib.sha256(package.read_bytes()).hexdigest()
            assert digest == item['sha256'], package
            relative = package.relative_to(PACKAGES).as_posix()
            sums.append(f'{digest}  {relative}')
            result = {'file': relative, 'bytes': item['bytes'], 'sha256': digest}
            if package.suffix == '.zip':
                with zipfile.ZipFile(package) as archive:
                    # Windows Forge archives use backslash path separators.
                    originals = {posixpath.normpath(n.replace('\\', '/')): n for n in archive.namelist()}
                    names = list(originals)
                    assert not [n for n in names if '/.storyide/' in n or '/data/' in n or n.endswith(('/.env', '/plugin_config.json'))]
                    source_paths = [n for n in names if n.endswith('/frontend/dist/.src-digest.json')]
                    assert len(source_paths) == 1
                    sources = json.loads(archive.read(originals[source_paths[0]]))['files']
                    assert sources
                    crlf_sources = 0
                    for name, expected in sources.items():
                        name = posixpath.normpath(name.replace('\\', '/'))
                        assert name.startswith('src/') and '..' not in PurePosixPath(name).parts
                        content = (SOURCE_ROOT / 'frontend' / name).read_bytes()
                        if hashlib.sha256(content).hexdigest() != expected:
                            # Git for Windows checks text out as CRLF; binary/file
                            # artifact hashes above remain byte-exact.
                            assert data['platform'] == 'win32' and b'\0' not in content, name
                            assert hashlib.sha256(content.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')).hexdigest() == expected, name
                            crlf_sources += 1
                    configs = [n for n in names if n.endswith('/sidecar/_internal/config.yaml')]
                    assert len(configs) == 1
                    check_config(yaml.safe_load(archive.read(originals[configs[0]])))
                    binaries = [n for n in names if n.endswith(('/sidecar/yanxu-sidecar', '/sidecar/yanxu-sidecar.exe'))]
                    assert len(binaries) == 1
                    with archive.open(originals[binaries[0]]) as binary:
                        header = binary.read(4096)
                    platform = data['platform']
                    if platform == 'linux':
                        assert header[:6] == b'\x7fELF\x02\x01' and int.from_bytes(header[18:20], 'little') == 62
                    elif platform == 'darwin':
                        assert int.from_bytes(header[:4], 'little') == 0xfeedfacf
                        assert int.from_bytes(header[4:8], 'little') == {'arm64': 0x100000c, 'x64': 0x1000007}[data['arch']]
                    elif platform == 'win32':
                        offset = int.from_bytes(header[0x3c:0x40], 'little')
                        assert header[:2] == b'MZ' and header[offset:offset+4] == b'PE\0\0'
                        assert int.from_bytes(header[offset+4:offset+6], 'little') == 0x8664
                    if platform != 'win32':
                        assert (archive.getinfo(originals[binaries[0]]).external_attr >> 16) & 0o111
                    for entry in archive.infolist():
                        if stat.S_ISLNK(entry.external_attr >> 16):
                            target = archive.read(entry).decode('utf-8')
                            assert not target.startswith('/'), (entry.filename, target)
                            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(entry.filename), target))
                            assert resolved.split('/')[0] == entry.filename.split('/')[0], entry.filename
                    result.update(frontend_sources=len(sources), windows_crlf_sources=crlf_sources, binary_target='verified', config_credentials='empty', author_data='absent', symlinks='relative')
            results.append(result)
    assert targets == {('darwin', 'arm64'), ('darwin', 'x64'), ('linux', 'x64'), ('win32', 'x64')}, targets
    assert len(results) == 7, len(results)
    (PACKAGES / 'SHA256SUMS').write_text('\n'.join(sorted(sums)) + '\n', encoding='utf-8')
    output = {'targets': 4, 'deliverables': results, 'result': 'passed'}
    (Path(__file__).parent / 'download-validation.json').write_text(json.dumps(output, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
