"""Host-local Node validation and dependency installation; no transaction ownership."""
import os
import shutil
import subprocess  # nosec B404 - fixed local Node and npm validation commands

from .deployment_filesystem import require, digest, entry, read_json, write_json


DEPENDENCY_MARKER = '.picture-frame-dependencies.json'


def node_environment():
    environment = dict(os.environ)
    environment.pop('NODE_OPTIONS', None)
    environment.pop('NODE_PATH', None)
    return environment


def validate_source(source, destination):
    """Validate source syntax/configuration and return the host Node identity."""
    print('\n\033[7m Verify repository webserver \033[0m', flush=True)
    print(f'Source:      {source}\nDestination: {destination}', flush=True)
    node = shutil.which('node')
    require(node is not None, 'Node.js is not available on PATH')
    node = os.path.abspath(node)
    environment = node_environment()
    for name in ('frameweb.js', 'frame.js', 'rolling-log.js', 'server-config.js'):
        subprocess.run([node, '--check', str(source / name)],  # nosec B603
                       check=True, env=environment)
    script = """console.log(JSON.stringify([process.version,process.platform,process.arch,process.versions.modules]));
const [source, dest] = process.argv.slice(2);
const path = require('node:path');
const config = require(path.join(source, 'server-config.js')).readConfig({ WEB_DIR: dest }, source);
if (config.webDir !== dest) throw Error('Incorrect configured web directory');
console.log('Verified WEB_DIR with explicit absolute path:', config.webDir);"""
    output = subprocess.run([node, '-', str(source), str(destination)],  # nosec B603
                            input=script, text=True, check=True, env=environment,
                            stdout=subprocess.PIPE).stdout
    identity, _, configuration = output.partition('\n')
    print('Node:', identity, flush=True)
    print(configuration, end='', flush=True)
    return identity


def dependency_key(source, identity, states=None):
    if states is None:
        states = {name: ['file', digest(source / name)]
                  for name in ('package.json', 'package-lock.json')}
    return {'version': 1, 'node': identity, 'package': states['package.json'][1],
            'lock': states['package-lock.json'][1]}


def validate_dependencies(source, root):
    """Check resolution strictly inside the host-local dependency tree."""
    node = shutil.which('node')
    require(node is not None, 'Node.js is not available on PATH')
    script = r"""const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const [source, root] = process.argv.slice(2);
const req = createRequire(path.join(root, 'frameweb.js'));
const manifest = JSON.parse(fs.readFileSync(path.join(source, 'package.json'), 'utf8'));
const lock = JSON.parse(fs.readFileSync(path.join(source, 'package-lock.json'), 'utf8'));
const expected = lock.packages['node_modules/express'].version;
if (manifest.dependencies.express !== lock.packages[''].dependencies.express)
    throw Error('Express manifest/lock mismatch');
const packagePath = fs.realpathSync(req.resolve('express/package.json'));
const entryPath = fs.realpathSync(req.resolve('express'));
const dependencyRoot = fs.realpathSync(path.join(root, 'node_modules'));
if (!packagePath.startsWith(dependencyRoot + path.sep) || !entryPath.startsWith(dependencyRoot + path.sep))
    throw Error('Express is not installed in host-local node_modules');
const installed = req('express/package.json').version;
if (installed !== expected) throw Error(`Express version mismatch: locked=${expected}, installed=${installed}`);
console.log('Express:', installed, entryPath);"""
    subprocess.run([os.path.abspath(node), '-', str(source), str(root)],  # nosec B603
                   input=script, text=True, check=True, env=node_environment())


def install_dependencies(source, staging, key):
    npm = shutil.which('npm')
    require(npm is not None, 'npm is not available on PATH')
    for name in ('package.json', 'package-lock.json'):
        shutil.copyfile(source / name, staging / name)
    require(dependency_key(staging, key['node']) == key, 'Dependency inputs changed during staging')
    print('Installing host-local Node dependencies with npm ci', flush=True)
    subprocess.run([os.path.abspath(npm), 'ci', '--omit=dev', '--ignore-scripts',  # nosec B603
                    '--no-audit', '--no-fund'], cwd=staging, check=True, env=node_environment())
    root = staging / 'node_modules'
    require(entry(root) == ['dir'], 'npm did not create a real node_modules directory')
    validate_dependencies(staging, staging)
    write_json(root / DEPENDENCY_MARKER, key)
    return root


def dependencies_current(destination, current, key):
    root = destination / 'node_modules'
    value = current.get('node_modules')
    return (value is not None and value[0] == 'tree'
            and (root / DEPENDENCY_MARKER).is_file()
            and read_json(root / DEPENDENCY_MARKER) == key)
