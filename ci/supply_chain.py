#!/usr/bin/env python3
"""Upgrade legacy npm integrity values and pin official GitLab job images."""
import argparse
import base64
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / 'webserver/package-lock.json'
GITLAB = ROOT / '.gitlab-ci.yml'
IMAGES = ('python:3.13-bookworm', 'node:22-bookworm')
LEGACY = {'array-flatten': '1.1.1', 'cookie-signature': '1.0.6',
          'methods': '1.1.2', 'utils-merge': '1.0.1'}
DIGEST = r'sha256:[0-9a-f]{64}'
INDEX_TYPES = ('application/vnd.oci.image.index.v1+json',
               'application/vnd.docker.distribution.manifest.list.v2+json')


def require(condition, message):
    if not condition:
        raise ValueError(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Unexpected registry redirect')


def fetch(url, headers=None):
    """Only callers' fixed HTTPS registry URLs; do not forward tokens on redirects."""
    with build_opener(NoRedirect()).open(Request(url, headers=headers or {}), timeout=45) as response:
        data = response.read(16 * 1024 * 1024 + 1)
        require(len(data) <= 16 * 1024 * 1024, 'Registry response exceeds size limit')
        return data, response.headers


def sri(data, algorithm):
    digest = hashlib.new(algorithm, data, usedforsecurity=(algorithm != 'sha1')).digest()
    return algorithm + '-' + base64.b64encode(digest).decode('ascii')


def valid_sri(value, algorithm):
    if not isinstance(value, str) or not value.startswith(algorithm + '-'):
        return False
    try:
        raw = base64.b64decode(value.split('-', 1)[1], validate=True)
        return len(raw) == hashlib.new(algorithm, usedforsecurity=False).digest_size and (
            value == algorithm + '-' + base64.b64encode(raw).decode('ascii'))
    except ValueError:
        return False


def _npm_package_url(path, package):
    url = package.get('resolved', '')
    parsed = urlsplit(url)
    require(path.startswith('node_modules/') and parsed.scheme == 'https'
            and parsed.netloc == 'registry.npmjs.org' and parsed.path.endswith('.tgz')
            and not parsed.query and not parsed.fragment,
            f'Unexpected npm package origin: {path}')
    return url


def _upgrade_legacy_integrity(contents, path, name, package, url, integrity, generate):
    require(generate and valid_sri(integrity, 'sha1')
            and LEGACY.get(name) == package.get('version'),
            f'Expected SHA-512 integrity for {path}')
    data, _ = fetch(url)
    require(sri(data, 'sha1') == integrity, f'Original SHA-1 mismatch: {path}')
    package['integrity'] = sri(data, 'sha512')
    # Preserve all other bytes of the lock, including its formatting.
    old = json.dumps(integrity)
    require(contents.count(old) == 1, f'Ambiguous legacy integrity: {path}')
    contents = contents.replace(old, json.dumps(package['integrity']), 1)
    print(f'Verified legacy tarball: {name}@{package["version"]} -> SHA-512')
    return contents


def npm_lock(contents, *, generate=False):
    lock = json.loads(contents)
    require(lock['lockfileVersion'] == 3 and '' in lock['packages'], 'Expected npm lockfile v3')
    count = upgraded = 0
    for path, package in lock['packages'].items():
        if not path:
            continue
        name = path.rsplit('node_modules/', 1)[-1]
        url = _npm_package_url(path, package)
        integrity = package.get('integrity', '')
        if valid_sri(integrity, 'sha512'):
            count += 1
            continue
        contents = _upgrade_legacy_integrity(contents, path, name, package, url, integrity, generate)
        upgraded += 1
        count += 1
    require(count > 0, 'Empty npm dependency lock')
    require(json.loads(contents) == lock, 'Unexpected npm lock modification')
    print(f'npm: {count} SHA-512 entries; {upgraded} upgraded')
    return contents


def image_digest(image):
    name, tag = image.split(':')
    repository = f'library/{name}'
    query = urlencode({'service': 'registry.docker.io', 'scope': f'repository:{repository}:pull'})
    data, _ = fetch('https://auth.docker.io/token?' + query)
    token = json.loads(data)['token']
    headers = {'Authorization': 'Bearer ' + token, 'Accept': ', '.join(INDEX_TYPES)}
    url = f'https://registry-1.docker.io/v2/{repository}/manifests/'
    data, response = fetch(url + tag, headers)
    digest = 'sha256:' + hashlib.sha256(data).hexdigest()
    require(response.get('Docker-Content-Digest') == digest, f'Manifest digest mismatch: {image}')
    index = json.loads(data)
    require(index.get('schemaVersion') == 2 and index.get('mediaType') in INDEX_TYPES,
            f'Expected multi-platform image index: {image}')
    require(any(item.get('platform', {}).get('os') == 'linux'
                and item.get('platform', {}).get('architecture') == 'amd64'
                and re.fullmatch(DIGEST, item.get('digest', ''))
                for item in index['manifests']), f'No Linux amd64 image: {image}')
    pinned, pinned_response = fetch(url + digest, headers)
    require(pinned == data and pinned_response.get('Docker-Content-Digest') == digest,
            f'Pinned manifest could not be verified: {image}')
    print(f'Verified {image}@{digest}')
    return digest


def gitlab_images(contents, *, generate=False):
    declarations = []
    for image in IMAGES:
        pattern = rf'(?m)^  image: {re.escape(image)}(?:@({DIGEST}))?$'
        matches = list(re.finditer(pattern, contents))
        require(len(matches) == 1, f'Expected one image declaration: {image}')
        match = matches[0]
        require(generate or match.group(1), f'Unpinned GitLab image: {image}')
        declarations.append((image, match.group(), match.group(1)))
    for image, declaration, digest in declarations:
        if digest is None:
            contents = re.sub(r'(?m)^' + re.escape(declaration) + '$',
                              declaration + '@' + image_digest(image), contents, count=1)
    return contents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('generate', 'check'))
    args = parser.parse_args()
    generate = args.command == 'generate'
    old_lock, old_gitlab = LOCK.read_text(), GITLAB.read_text()
    # Resolve and verify everything before any write. No version upgrades.
    lock = npm_lock(old_lock, generate=generate)
    gitlab = gitlab_images(old_gitlab, generate=generate)
    if generate:
        require(LOCK.read_text() == old_lock and GITLAB.read_text() == old_gitlab,
                'Inputs changed during verification; retry')
        for path, old, new in ((LOCK, old_lock, lock), (GITLAB, old_gitlab, gitlab)):
            if old != new:
                path.write_text(new)
    print('PASS: npm SHA-512 integrity and GitLab image pins')


if __name__ == '__main__':
    main()
