#!/bin/bash

(
    set -o pipefail
    dir="${HOME}/Dropbox/Camera Uploads"
    repo="${HOME}/bin/all/picture-frame"
    python="${HOME}/.local/python3/bin/python3"
    state="${XDG_STATE_HOME:-$HOME/.local/state}/picture-frame/relocation-receipts"
    # The organizer owns the native Dropbox tree on clevo. Do not create
    # host-local evidence against another host's database or mapping.
    [[ $(hostname -s) == clevo ]] || { echo 'Organizer receipts require clevo' >&2; exit 1; }
    if [[ -e "$HOME/.local/libexec/picture-frame-camera/organize.bash" || -L "$HOME/.local/libexec/picture-frame-camera/organize.bash" || -e "$HOME/.local/libexec/picture-frame-camera-cu5e/organize.bash" || -L "$HOME/.local/libexec/picture-frame-camera-cu5e/organize.bash" ]]; then
        echo 'DEFER: legacy mover disabled; use the CameraUploads organizer launcher' >&2
        exit 1
    fi
    [[ -x $python && -f $repo/pictureframe/relocation_receipt.py ]] || exit 1
    cd "$dir" || exit 1
    (umask 077; mkdir -p -- "$state") || exit 1
    [[ -d $state && ! -L $state && -O $state && $(stat -c %a -- "$state") == 700 ]] || exit 1
    echo "Organizing ${dir}"
    receipt_command() {
        (cd "$repo" && "$python" -B -m pictureframe.relocation_receipt "$@")
    }
    find . -maxdepth 1 -type f -print0 | sort -z |
        (
            status=0
            run=''
            sequence=0
            while IFS= read -r -d '' line; do
                line=${line#./}
                ts=''
                if [[ $line =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}[[:space:]][0-9]{2}\.[0-9]{2}\.[0-9]{2} ]]; then
                    date=${line:0:10}
                    year=${date%%-*}
                    month="$year/${date%-*}"
                    ts=${line:0:19}
                    ts=${ts//./:}
                    if ! date -d "$ts" +%s >/dev/null; then
                        status=1; continue
                    fi
                else
                    year=$(date -r "./$line" '+%Y') && month=$(date -r "./$line" '+%Y/%Y-%m') || { status=1; continue; }
                fi
                destination="$month/$line"
                # Preserve originals and avoid ambiguous replacement of an indexed file.
                if [[ -e $destination || -L $destination ]]; then
                    printf 'DEFER: destination already exists: %q\n' "$destination" >&2
                    status=1; continue
                fi
                if [[ -z $run ]]; then
                    run=$(mktemp -d "$state/run-XXXXXXXX") || exit 1
                fi
                sequence=$((sequence + 1))
                receipt="$run/receipt-$sequence.json"
                if ! receipt_command organizer-prepare "CameraUploads/$line" "CameraUploads/$destination" "$receipt"; then
                    printf 'DEFER: unable to establish relocation evidence: %q\n' "$line" >&2
                    status=1; continue
                fi
                if ! mkdir -p -- "$month"; then status=1; continue; fi
                if [[ $ts ]] && ! touch -d "$ts" -- "$line"; then status=1; continue; fi
                if ! mv -vnT -- "$line" "$destination" || [[ -e $line || -L $line || ! -f $destination || -L $destination ]]; then
                    printf 'DEFER: move not completed: %q\n' "$line" >&2
                    status=1; continue
                fi
                if [[ -f $receipt ]]; then
                    if ! receipt_command verify "$receipt"; then
                        printf 'PENDING: move completed; receipt verification failed: %q\n' "$receipt" >&2
                        status=1
                    fi
                fi
                # Retain the organizer's original first-file timestamp convention.
                month_files=("$month"/*)
                year_files=("$year"/*/*)
                touch -r "${month_files[0]}" -- "$month" &&
                    touch -r "${year_files[0]}" -- "$year" || status=1
            done
            exit "$status"
        )
)
