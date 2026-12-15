#! /bin/bash

if ((${#BASH_SOURCE[*]} == 1)); then
    export LOG_SIZE=2400
    "${0%/*}/../all/wrap_script.bash" "$0" "$@"
    exit $?
fi

(
    repo="$HOME/bin/all/picture-frame"
    python="$HOME/.local/python3/bin/python3"
    [[ $(hostname -s) == clevo ]] || exit 1
    [[ -x $python ]] || exit 1
    cd "$repo" || exit 1
    "$python" -B -m pictureframe.relocation_automatic
)
