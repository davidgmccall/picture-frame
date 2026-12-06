#!/usr/bin/env bash
# Deploy managed webserver assets; never start the server.
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: deploy-webserver.bash [--source DIR] [--dest DIR] [--dry-run | --apply | --rollback BACKUP | --list-backups | --prune KEEP]
  --source DIR   Repository webserver directory (default: next to this script)
  --dest DIR     Existing deployment directory (default: ~/FramePhotosWeb)
  --dry-run      Validate and show changes without writing (default)
  --apply        Back up changed assets and apply the deployment
  --rollback     Restore a backup; refuse unexpected changes
  --list-backups Show this destination’s snapshots and logical sizes
  --prune KEEP   Remove older valid snapshots, retaining at least KEEP (>=1)
Requires Python 3, Node.js and flock; npm is needed for dependency installation.
No service restart.
HELP
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
SOURCE="$(dirname -- "$(realpath -- "${BASH_SOURCE[0]}")")/webserver"
DEST="$HOME/FramePhotosWeb"
MODE=--dry-run
BACKUP=''
MODE_SET=0
while (($#)); do
    case "$1" in
        --source|--dest)
            (($# >= 2)) || die "Missing argument for $1"
            if [[ $1 == --source ]]; then SOURCE=$2; else DEST=$2; fi
            shift 2 ;;
        --dry-run|--apply|--rollback|--list-backups|--prune)
            ((MODE_SET == 0)) || die 'Choose only one operation'
            MODE_SET=1; MODE=$1; shift
            if [[ $MODE == --rollback || $MODE == --prune ]]; then
                (($#)) || die "Missing argument for $MODE"; BACKUP=$1; shift
            fi ;;
        -h|--help) usage; exit 0 ;;
        *) die "Unknown option: $1" ;;
    esac
done
[[ -d $DEST && ! -L $DEST ]] || die "Destination must be an existing real directory: $DEST"
DEST=$(realpath -e -- "$DEST")
SCRIPT_DIR=$(dirname -- "$(realpath -- "${BASH_SOURCE[0]}")")
CACHE="$HOME/.cache/picture-frame"
if [[ $MODE != --dry-run && $MODE != --list-backups ]]; then
    umask 077
    mkdir -p -- "$CACHE"
    exec 9>>"$CACHE/deploy-webserver.lock"
    flock -n 9 || die 'Another deployment is running'
fi
# Rollback uses its own verified snapshot, not the current source tree.
if [[ $MODE == --rollback || $MODE == --list-backups || $MODE == --prune ]]; then
    exec "${PYTHON:-python3}" "$SCRIPT_DIR/deploy-webserver.py" "$MODE" "$DEST" "$BACKUP"
fi
[[ -d $SOURCE ]] || die "Missing source: $SOURCE"
SOURCE=$(realpath -e -- "$SOURCE")
[[ $SOURCE != "$DEST" && $SOURCE != "$DEST/"* && $DEST != "$SOURCE/"* && $DEST != / ]] || die 'Source and destination must be separate trees'
exec "${PYTHON:-python3}" "$SCRIPT_DIR/deploy-webserver.py" "$MODE" "$DEST" "$SOURCE"
