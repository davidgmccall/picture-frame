#!/usr/bin/env bash
# Disposable fixture; offline npm installs a local fake Express tarball; no server launched.
set -euo pipefail
ROOT=$(dirname -- "$(dirname -- "$(realpath -- "${BASH_SOURCE[0]}")")")
SCRIPT="$ROOT/deploy-webserver.bash"
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT
export HOME="$WORK/home"
SOURCE="$WORK/source with spaces"
DEST="$HOME/FramePhotosWeb"
mkdir -p "$SOURCE"/{icons,favicon,node_modules/express} "$DEST"
for file in frameweb.js frame.js rolling-log.js; do printf '// fixture\n' > "$SOURCE/$file"; done
for file in frame.html frame.css; do touch "$SOURCE/$file"; done
cp "$ROOT/webserver/server-config.js" "$SOURCE/server-config.js"
# Real offline npm install from a local tarball. Never access the registry.
export npm_config_offline=true
export npm_config_cache="$WORK/npm-cache"
VERSION=4.22.3
mkdir -p "$WORK/express-package"
printf '{"name":"express","version":"%s","main":"index.js"}\n' "$VERSION" > "$WORK/express-package/package.json"
printf 'throw Error("must not execute Express");\n' > "$WORK/express-package/index.js"
(cd "$WORK/express-package" && npm pack --pack-destination "$WORK" --ignore-scripts >/dev/null)
node - "$SOURCE" "$WORK/express-$VERSION.tgz" <<'JS'
const fs = require('node:fs');
const path = require('node:path');
const [source, tarball] = process.argv.slice(2);
fs.writeFileSync(path.join(source, 'package.json'), JSON.stringify({name:'fixture',version:'1.0.0',dependencies:{express:'file:' + tarball}}));
JS
(cd "$SOURCE" && npm install --package-lock-only --ignore-scripts --no-audit --no-fund >/dev/null)
rm -rf "$SOURCE/node_modules"
mkdir "$WORK/legacy-node-modules"
ln -s "$WORK/legacy-node-modules" "$DEST/node_modules"
printf 'image bytes' > "$DEST/cur.png"
printf 'unrelated' > "$DEST/unrelated.js"
ln -s ../old/frameweb.js "$DEST/frameweb.js"
ln -s ../old/frontdoor.js "$DEST/frontdoor.js"
ln -s frame.html "$DEST/index.html"
ln -s "$SOURCE/icons" "$DEST/icons"
mkdir -p "$SOURCE/icons/nested"
printf 'old asset' > "$SOURCE/icons/nested/icon.svg"
printf 'favicon' > "$SOURCE/favicon/favicon.ico"
mkdir -p "$SOURCE/icons/artwork" "$SOURCE/icons/.hidden" "$SOURCE/icons/tests"
printf 'editable artwork' > "$SOURCE/favicon/favicon.xcf"
printf 'artwork' > "$SOURCE/icons/artwork/icon.psd"
printf 'hidden' > "$SOURCE/icons/.hidden/icon.png"
printf 'test' > "$SOURCE/icons/tests/icon.png"
STATE="$HOME/.local/state/picture-frame"
run() { bash "$SCRIPT" --source "$SOURCE" --dest "$DEST" "$@"; }
run --dry-run
[[ ! -e $HOME/.cache && ! -e $STATE && $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
# Validate before changing anything, and preserve unknown files.
mv "$SOURCE/frame.css" "$SOURCE/frame.css.tmp"
if run --apply; then echo 'Expected missing source failure'; exit 1; fi
mv "$SOURCE/frame.css.tmp" "$SOURCE/frame.css"
# Invalid JavaScript or non-regular assets must fail before mutation.
printf 'not valid JavaScript {' > "$SOURCE/frame.js"
if run --apply; then echo 'Expected syntax validation failure'; exit 1; fi
printf '// fixture\n' > "$SOURCE/frame.js"
ln -s "$SOURCE/frame.css" "$SOURCE/icons/foreign.svg"
if run --apply; then echo 'Expected source asset symlink refusal'; exit 1; fi
rm "$SOURCE/icons/foreign.svg"
[[ $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
for conflict in kitchen.js frame.js; do
    printf 'unmanaged file' > "$DEST/$conflict"
    if run --apply; then echo 'Expected unmanaged file refusal'; exit 1; fi
    [[ $(cat "$DEST/$conflict") == 'unmanaged file' && $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
    rm "$DEST/$conflict"
done
run --apply
for name in frameweb.js frame.js frame.html frame.css rolling-log.js server-config.js package.json package-lock.json; do
    [[ -f $DEST/$name && ! -L $DEST/$name ]]
    cmp "$SOURCE/$name" "$DEST/$name"
done
[[ ! -L $DEST/index.html && ! -L $DEST/icons && ! -L $DEST/favicon && ! -e $DEST/frontdoor.js && ! -L $DEST/frontdoor.js ]]
cmp "$DEST/index.html" "$SOURCE/frame.html"
cmp "$DEST/icons/nested/icon.svg" "$SOURCE/icons/nested/icon.svg"
[[ ! -e $DEST/favicon/favicon.xcf && ! -e $DEST/icons/artwork && ! -e $DEST/icons/.hidden && ! -e $DEST/icons/tests ]]
[[ -d $DEST/node_modules && ! -L $DEST/node_modules && ! -e $SOURCE/node_modules ]]
# Copied server resolves the locally installed dependencies, without executing Express.
node - "$DEST" "$VERSION" <<'JS'
const {createRequire} = require('node:module');
const path = require('node:path');
const req = createRequire(path.join(process.argv[2], 'frameweb.js'));
if (req('express/package.json').version !== process.argv[3]) throw Error('wrong deployed dependency');
JS
preserved() { [[ $(cat "$DEST/cur.png") == 'image bytes' && $(cat "$DEST/unrelated.js") == unrelated ]]; }
preserved
BACKUPS=("$STATE"/web-files.*)
[[ ${#BACKUPS[@]} == 1 ]]
MIGRATION=${BACKUPS[0]}
run --apply
BACKUPS=("$STATE"/web-files.*)
[[ ${#BACKUPS[@]} == 1 ]]
# Source changes must not change deployed bytes until deployment runs.
printf '// changed source\n' > "$SOURCE/frame.js"
[[ $(cat "$DEST/frame.js") == '// fixture' ]]
printf 'new asset' > "$SOURCE/icons/new.svg"
rm "$SOURCE/icons/nested/icon.svg"
run --dry-run
[[ $(cat "$DEST/frame.js") == '// fixture' && -f $DEST/icons/nested/icon.svg && ! -e $DEST/icons/new.svg ]]
run --apply
[[ $(cat "$DEST/frame.js") == '// changed source' && ! -e $DEST/icons/nested/icon.svg && $(cat "$DEST/icons/new.svg") == 'new asset' ]]
BACKUPS=("$STATE"/web-files.*)
[[ ${#BACKUPS[@]} == 2 ]]
UPDATE=''
for backup in "${BACKUPS[@]}"; do [[ $backup == "$MIGRATION" ]] || UPDATE=$backup; done
[[ -n $UPDATE ]]
[[ -z $(find "$UPDATE/blobs" -maxdepth 1 -name "*.tree" -print) ]]
# A stale backup cannot roll back a newer generation, and edits are preserved.
if run --rollback "$MIGRATION"; then echo 'Expected stale backup refusal'; exit 1; fi
printf 'external edit' > "$DEST/frame.js"
if run --apply; then echo 'Expected modified managed file refusal'; exit 1; fi
if run --rollback "$UPDATE"; then echo 'Expected rollback conflict'; exit 1; fi
[[ $(cat "$DEST/frame.js") == 'external edit' ]]
cp "$SOURCE/frame.js" "$DEST/frame.js"
# Unknown nested data is protected, not removed by directory cleanup.
printf 'private asset' > "$DEST/icons/private.txt"
if run --apply; then echo 'Expected unknown asset refusal'; exit 1; fi
[[ $(cat "$DEST/icons/private.txt") == 'private asset' ]]
rm "$DEST/icons/private.txt"
# Rollback restores actual old bytes, even if repository files have changed.
printf '// later source\n' > "$SOURCE/frame.js"
run --rollback "$UPDATE"
[[ $(cat "$DEST/frame.js") == '// fixture' && $(cat "$DEST/icons/nested/icon.svg") == 'old asset' && ! -e $DEST/icons/new.svg ]]
run --rollback "$UPDATE"
preserved
# A migration backup restores old symlinks and removes copied directories.
run --rollback "$MIGRATION"
[[ $(readlink "$DEST/frameweb.js") == ../old/frameweb.js && $(readlink "$DEST/icons") == "$SOURCE/icons" && $(readlink "$DEST/frontdoor.js") == ../old/frontdoor.js && $(readlink "$DEST/index.html") == frame.html ]]
[[ ! -e $DEST/frame.js && ! -L $DEST/frame.js && ! -e $DEST/favicon ]]
run --rollback "$MIGRATION"
[[ $(readlink "$DEST/node_modules") == "$WORK/legacy-node-modules" ]]
preserved
# Restore fixture source for integration tests.
printf '// fixture\n' > "$SOURCE/frame.js"
rm "$SOURCE/icons/new.svg"
printf 'old asset' > "$SOURCE/icons/nested/icon.svg"
echo 'PASS: Copy migration, content isolation, updates, obsolete assets, manifest conflicts, byte rollback and preservation'

# Apply/rollback use the same lock including a no-change apply.
run --apply
BACKUPS=("$STATE"/web-files.*)
COUNT=${#BACKUPS[@]}
(
    flock -x 8
    if run --apply; then echo 'Expected lock contention'; exit 1; fi
    if run --rollback "$MIGRATION"; then echo 'Expected rollback contention'; exit 1; fi
    if run --prune 1; then echo 'Expected prune contention'; exit 1; fi
    run --list-backups
    run --dry-run
) 8>>"$HOME/.cache/picture-frame/deploy-webserver.lock"
run --apply
BACKUPS=("$STATE"/web-files.*)
[[ ${#BACKUPS[@]} == "$COUNT" ]]
# Find latest migration backup without timestamp ordering.
LATEST=''
for candidate in "${BACKUPS[@]}"; do
    if [[ $candidate != "$MIGRATION" && $candidate != "$UPDATE" ]]; then LATEST=$candidate; fi
done
[[ -n $LATEST ]]
run --rollback "$LATEST"
echo 'PASS: Apply and rollback share lock; no-op is locked; dry run is advisory'

# Inject interruptions and late arrivals into the real Python helper without
# adding production failpoints. The wrapper's flock remains held across exec.
INJECT="$WORK/inject.py"
cat > "$INJECT" <<'PYINJECT'
#!/usr/bin/env python3
import importlib.util
import os
from pathlib import Path
import signal
import sys
sys.path.insert(0, str(Path(sys.argv[1]).resolve().parent))
spec = importlib.util.spec_from_file_location('deployment', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = module.replace_entry

def replace(destination, name, value, old, blobs, staging):
    if os.environ['INJECT_MODE'] == 'late' and name == 'frame.js' and old is None:
        link = module.os.link
        def inject_link(source, target):
            Path(target).write_text('external writer')
            return link(source, target)
        module.os.link = inject_link
    original(destination, name, value, old, blobs, staging)
    if os.environ['INJECT_MODE'] == 'kill-file' and name == 'frame.js' and value is not None:
        os.kill(os.getpid(), signal.SIGKILL)
    if os.environ['INJECT_MODE'] == 'kill-deps' and name == 'node_modules' and value is None:
        os.kill(os.getpid(), signal.SIGKILL)
    if os.environ['INJECT_MODE'] == 'kill' and name == 'icons' and value is None:
        os.kill(os.getpid(), signal.SIGKILL)

module.replace_entry = replace
try:
    module.main(sys.argv[2], Path(sys.argv[3]), sys.argv[4])
except OSError as exc:
    print(f'ERROR (injected): {exc}', file=sys.stderr)
    sys.exit(1)
PYINJECT
chmod +x "$INJECT"
if INJECT_MODE=kill PYTHON="$INJECT" run --apply; then echo 'Expected interrupted directory migration'; exit 1; fi
[[ ! -e $DEST/icons && ! -L $DEST/icons ]]
PENDING=("$STATE"/web-pending-*.json)
[[ ${#PENDING[@]} == 1 && -f ${PENDING[0]} ]]
INTERRUPTED=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["backup"])' "${PENDING[0]}")
if run --dry-run; then echo 'Expected pending transaction advisory'; exit 1; fi
if run --prune 1; then echo 'Expected pending prune refusal'; exit 1; fi
run --list-backups
run --rollback "$INTERRUPTED"
[[ $(readlink "$DEST/icons") == "$SOURCE/icons" && $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
if INJECT_MODE=kill PYTHON="$INJECT" run --apply; then echo 'Expected interrupted directory migration'; exit 1; fi
run --apply
[[ -d $DEST/icons && ! -L $DEST/icons && -f $DEST/icons/nested/icon.svg ]]
[[ ! -e ${PENDING[0]} ]]
# Interrupt a regular-file update after publication and restore old bytes.
printf '// changed after migration\n' > "$SOURCE/frame.js"
printf 'body {}\n' > "$SOURCE/frame.css"
if INJECT_MODE=kill-file PYTHON="$INJECT" run --apply; then echo 'Expected interrupted copied file update'; exit 1; fi
[[ $(cat "$DEST/frame.js") == '// changed after migration' ]]
INTERRUPTED=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["backup"])' "${PENDING[0]}")
run --rollback "$INTERRUPTED"
[[ $(cat "$DEST/frame.js") == '// fixture' && ! -s $DEST/frame.css ]]
printf '// fixture\n' > "$SOURCE/frame.js"
: > "$SOURCE/frame.css"
# No stale temporary directory after automatic recovery.
shopt -s nullglob
STAGES=("$DEST"/.picture-frame-stage-*)
[[ ${#STAGES[@]} == 0 ]]
# Missing file created during deployment must not overwrite a late writer.
rm "$DEST/frame.js"
if INJECT_MODE=late PYTHON="$INJECT" run --apply; then echo 'Expected late arrival refusal'; exit 1; fi
[[ $(cat "$DEST/frame.js") == 'external writer' ]]
rm "$DEST/frame.js"
run --apply
cmp "$DEST/frame.js" "$SOURCE/frame.js"
preserved
# A prior copy deployment may have owned artwork. Simulate its manifest entry
# exactly, so cleanup removes only owned bytes and rollback can restore them.
cp "$SOURCE/favicon/favicon.xcf" "$DEST/favicon/favicon.xcf"
python3 - "$STATE" "$DEST" <<'PYMANIFEST'
import hashlib, json, sys
from pathlib import Path
state, dest = map(Path, sys.argv[1:])
manifest = next(state.glob('web-manifest-*.json'))
data = json.loads(manifest.read_text())
data['favicon/favicon.xcf'] = ['file', hashlib.sha256((dest / 'favicon/favicon.xcf').read_bytes()).hexdigest()]
manifest.write_text(json.dumps(data))
PYMANIFEST
run --dry-run
[[ -f $DEST/favicon/favicon.xcf ]]
run --apply
[[ ! -e $DEST/favicon/favicon.xcf && -f $DEST/favicon/favicon.ico ]]
# Unowned artwork must not be silently deleted.
printf 'private artwork' > "$DEST/favicon/private.xcf"
if run --apply; then echo 'Expected unknown artwork refusal'; exit 1; fi
[[ $(cat "$DEST/favicon/private.xcf") == 'private artwork' ]]
rm "$DEST/favicon/private.xcf"
run --apply
echo 'PASS: Runtime allowlist, owned artwork cleanup and unowned artwork protection'
# An unchanged startup must not execute npm at all. Use a failing npm shim.
mkdir "$WORK/no-npm"
printf '#!/bin/sh\nexit 97\n' > "$WORK/no-npm/npm"
chmod +x "$WORK/no-npm/npm"
PATH="$WORK/no-npm:$PATH" run --apply
# Upgrade from a second offline tarball, preserving the old dependency bytes
# and the live lockfile when installation fails or is interrupted.
cp "$SOURCE/package.json" "$WORK/old-package.json"
cp "$SOURCE/package-lock.json" "$WORK/old-package-lock.json"
printf '{"name":"express","version":"4.22.4","main":"index.js"}\n' > "$WORK/express-package/package.json"
(cd "$WORK/express-package" && npm pack --pack-destination "$WORK" --ignore-scripts >/dev/null)
node - "$SOURCE" "$WORK/express-4.22.4.tgz" <<'JSUPGRADE'
const fs = require('node:fs');
const p = process.argv[2] + '/package.json';
const manifest = JSON.parse(fs.readFileSync(p));
manifest.dependencies.express = 'file:' + process.argv[3];
fs.writeFileSync(p, JSON.stringify(manifest));
JSUPGRADE
(cd "$SOURCE" && npm install --package-lock-only --ignore-scripts --no-audit --no-fund >/dev/null)
installed_version() { node -p "require(process.argv[1]).version" "$DEST/node_modules/express/package.json"; }
PATH="$WORK/no-npm:$PATH" run --dry-run
[[ $(installed_version) == "$VERSION" ]]
if PATH="$WORK/no-npm:$PATH" run --apply; then echo 'Expected npm failure'; exit 1; fi
[[ $(installed_version) == "$VERSION" ]]
cmp "$DEST/package-lock.json" "$WORK/old-package-lock.json"
# Force interruption exactly after removal of the old dependency tree.
if INJECT_MODE=kill-deps PYTHON="$INJECT" run --apply; then echo 'Expected interrupted dependency update'; exit 1; fi
[[ ! -e $DEST/node_modules ]]
INTERRUPTED=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["backup"])' "${PENDING[0]}")
run --rollback "$INTERRUPTED"
[[ $(installed_version) == "$VERSION" ]]
cmp "$DEST/package-lock.json" "$WORK/old-package-lock.json"
if INJECT_MODE=kill-deps PYTHON="$INJECT" run --apply; then echo 'Expected interrupted dependency update'; exit 1; fi
PATH="$WORK/no-npm:$PATH" run --apply
[[ $(installed_version) == 4.22.4 ]]
cmp "$DEST/package-lock.json" "$SOURCE/package-lock.json"
PATH="$WORK/no-npm:$PATH" run --apply
cp "$WORK/old-package.json" "$SOURCE/package.json"
cp "$WORK/old-package-lock.json" "$SOURCE/package-lock.json"
run --apply
[[ $(installed_version) == "$VERSION" ]]
preserved
echo 'PASS: Offline npm migration, no-op without npm, failed install preservation, interrupted dependency update recovery and version changes'
# Retention is destination-scoped; maintenance needs neither source nor npm.
BACKUPS=("$STATE"/web-files.*)
[[ ${#BACKUPS[@]} -le 5 ]]
bash "$SCRIPT" --source "$WORK/missing" --dest "$DEST" --list-backups
bash "$SCRIPT" --source "$WORK/missing" --dest "$DEST" --prune 2
BACKUPS=("$STATE"/web-files.*)
[[ ${#BACKUPS[@]} == 2 ]]
preserved
echo 'PASS: Retention, backup inventory, explicit pruning and unchanged tree omission'
# Reset the destination and persistent state for independent startup scenarios.
rm -rf -- "$DEST" "$STATE"
mkdir "$DEST"
printf 'image bytes' > "$DEST/cur.png"
printf unrelated > "$DEST/unrelated.js"
ln -s ../old/frameweb.js "$DEST/frameweb.js"
ln -s ../old/frontdoor.js "$DEST/frontdoor.js"
ln -s frame.html "$DEST/index.html"
shopt -u nullglob
echo 'PASS: SIGKILL during migration, rollback/reapply recovery, staging cleanup and late-file protection'

# Exercise the Python deployment entry with the real helper and parser. The
# probe uses the production prepare_deployment function without starting GUI/Node.
PROJECT="$WORK/project with spaces"
mkdir -p "$PROJECT"
cp "$ROOT/start-picture-frame.bash" "$ROOT/deploy-webserver.bash" "$ROOT/deploy-webserver.py" "$PROJECT/"
cp -r "$ROOT/envconfigparser" "$PROJECT/"
mkdir -p "$PROJECT/pictureframe"
cp "$ROOT/pictureframe/"{__init__.py,web_server.py,application_lifecycle.py,web_assets.py,deployment_filesystem.py,deployment_dependencies.py,deployment_backups.py} "$PROJECT/pictureframe/"
cp -r "$SOURCE" "$PROJECT/webserver"
cat > "$PROJECT/picture-frame.py" <<'PYAPP'
import json
import os
import sys
import socket
from pathlib import Path
from envconfigparser import EnvConfigParser
from pictureframe.web_server import prepare_deployment
config = EnvConfigParser()
config.read(Path(__file__).with_suffix('.ini'))
if '--help' not in sys.argv[1:]:
    prepare_deployment(config[socket.gethostname()].get('WEB_DIR'), sys.argv[1:])
Path(os.environ['HOME'], 'started.json').write_text(json.dumps(sys.argv[1:]))
# Real process replacement: remove one managed file, then run the same entry
# again from another cwd. The second launch must repair it unless bypassed.
if os.environ.pop('TEST_REEXEC', '') == '1':
    Path(os.environ['HOME'], 'FramePhotosWeb', 'frame.js').unlink()
    entry = str(Path(__file__).resolve())
    os.chdir(os.environ['HOME'])
    os.execv(sys.executable, [sys.executable, entry, *sys.argv[1:]])
PYAPP
export PYTHON=${PYTHON:-python3}
launch() { (cd "$WORK" && "$PYTHON" "$PROJECT/picture-frame.py" "$@"); }
launcher() { (cd "$WORK" && bash "$PROJECT/start-picture-frame.bash" "$@"); }
config() { printf '[DEFAULT]\nWEB_DIR = %s\n' "$1" > "$PROJECT/picture-frame.ini"; }
assert_args() { "$PYTHON" - "$HOME/started.json" "$@" <<'PYARGS'
import json
import sys
from pathlib import Path
assert json.loads(Path(sys.argv[1]).read_text()) == sys.argv[2:]
PYARGS
}
# Blank and repository-direct configurations do not invoke the helper.
config ''
launch --nopushover
assert_args --nopushover
[[ $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
config "$PROJECT/webserver/"
launch --nopushover
assert_args --nopushover
[[ $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
# Any repository-contained path is left alone, including through an alias.
mkdir -p "$PROJECT/other/nested"
ln -s "$PROJECT/other" "$HOME/internal-alias"
for internal in "$PROJECT" "$PROJECT/other/nested" "$HOME/internal-alias/nested"; do
    config "$internal/"
    launch --nopushover
    [[ ! -e $PROJECT/other/nested/frame.js && ! -e $PROJECT/frame.js ]]
done
# Arbitrary external destinations, including aliases, are managed.
CUSTOM="$HOME/custom web"
mkdir -p "$CUSTOM"
printf 'custom image' > "$CUSTOM/cur.png"
config "$CUSTOM/"
launch --nopushover
[[ ! -L $CUSTOM/frame.js ]] && cmp "$CUSTOM/frame.js" "$PROJECT/webserver/frame.js"
[[ $(cat "$CUSTOM/cur.png") == 'custom image' ]]
ln -s "$CUSTOM" "$HOME/external-alias"
rm "$CUSTOM/frame.js"
config "$HOME/external-alias/"
launch --nopushover
[[ ! -L $CUSTOM/frame.js ]] && cmp "$CUSTOM/frame.js" "$PROJECT/webserver/frame.js"
[[ $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
# An ancestor of the repository is not a safe deployment target.
config "$WORK/"
rm "$HOME/started.json"
if launch --nopushover; then echo 'Expected ancestor destination failure'; exit 1; fi
[[ ! -e $HOME/started.json && ! -e $WORK/frame.js ]]
# Host override and environment expansion use the application's parser.
config ''
# Preserve the literal ${HOME} for the configuration parser to expand.
printf '\n[%s]\nWEB_DIR = %s\n' "$(hostname)" "\${HOME}/FramePhotosWeb/" >> "$PROJECT/picture-frame.ini"
launcher --no-deploy --nopushover 'arg with spaces'
assert_args --no-deploy --nopushover 'arg with spaces'
[[ $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
launch --help
assert_args --help
[[ $(readlink "$DEST/frameweb.js") == ../old/frameweb.js ]]
# A failed deployment must prevent the application from starting.
rm "$HOME/started.json"
touch "$DEST/kitchen.js"
if launch --nopushover; then echo 'Expected Python deployment failure'; exit 1; fi
[[ ! -e $HOME/started.json && -f $DEST/kitchen.js ]]
rm "$DEST/kitchen.js"
# Normal launch repairs links and preserves generated data.
launch --nopushover 'arg with spaces'
assert_args --nopushover 'arg with spaces'
[[ ! -L $DEST/frameweb.js && $(cat "$DEST/cur.png") == 'image bytes' ]]
cmp "$DEST/frameweb.js" "$PROJECT/webserver/frameweb.js"
BACKUPS=("$STATE"/web-files.*)
COUNT=${#BACKUPS[@]}
launch --nopushover
BACKUPS=("$STATE"/web-files.*)
[[ ${#BACKUPS[@]} == "$COUNT" ]]
# A real exec replacement runs deployment again, and retains the bypass.
TEST_REEXEC=1 launch --nopushover
[[ -f $DEST/frame.js && ! -L $DEST/frame.js ]]
assert_args --nopushover
TEST_REEXEC=1 launch --no-deploy --nopushover
[[ ! -e $DEST/frame.js && ! -L $DEST/frame.js ]]
assert_args --no-deploy --nopushover
launcher --nopushover
[[ -f $DEST/frame.js && ! -L $DEST/frame.js ]]
# Missing destination fails rather than creating one or reaching app startup.
mv "$DEST" "$DEST.saved"
rm "$HOME/started.json"
if launch --nopushover; then echo 'Expected missing destination failure'; exit 1; fi
[[ ! -e $DEST && ! -e $HOME/started.json ]]
echo 'PASS: Python automatic deployment, direct launch, launcher forwarding, exec replacement, bypass and failure protection'
