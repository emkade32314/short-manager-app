#!/bin/sh
# Podmienia aplikację na nowszą i cofa zmianę, gdy nowa nie wstanie. Program uruchamia ten skrypt tuż przed swoim zamknięciem.
#   podmien.sh OBECNA NOWA PID PORT WERSJA FOLDER [argumenty aplikacji…]
# Wynik zostaje w FOLDER/wynik.txt: „dobra WERSJA” albo „zla WERSJA powód”. Kod 1: aplikacja została taka, jaka była.
app="$1"; new="$2"; pid="$3"; port="$4"; version="$5"; folder="$6"; shift 6
before="$folder/poprzednia.app"

result() { printf '%s\n' "$1" > "$folder/wynik.nowy" && mv -f "$folder/wynik.nowy" "$folder/wynik.txt"; }
running() { ps -axww -o pid=,command= | INSIDE="$app/Contents/" awk 'index($0, ENVIRON["INSIDE"]) {print $1}'; }
answers() { /usr/bin/curl -s -m 2 "http://127.0.0.1:$port/api/state" | grep -qF "\"version\": \"$1\""; }

# wait_for SEKUNDY POLECENIE…: czeka, aż polecenie się uda
wait_for() { left=$(($1 * 5)); shift; until "$@"; do left=$((left - 1)); [ "$left" -gt 0 ] || return 1; sleep 0.2; done; }
closed() { ! kill -0 "$pid" 2>/dev/null; }
none_running() { [ -z "$(running)" ]; }

[ -d "$new" ] || exit 1
kill -TERM "$pid" 2>/dev/null
wait_for "${SM_CLOSE_LIMIT:-60}" closed || exit 1
wait_for 10 none_running || running | xargs kill -KILL 2>/dev/null

rm -rf "$before"
if ! mv "$app" "$before"; then
    result "zla $version Mac nie pozwolił podmienić aplikacji."
    open -g -a "$app" --args --after-update "$@"
    exit 1
fi
if mv "$new" "$app"; then
    open -g -a "$app" --args --after-update "$@"
    if wait_for "${SM_START_LIMIT:-60}" answers "$version"; then
        rm -rf "$before"
        result "dobra $version"
        exit 0
    fi
    why="Nowa wersja nie odpowiedziała."
else
    why="Nie udało się przenieść nowej wersji na miejsce."
fi

running | xargs kill -TERM 2>/dev/null
wait_for 5 none_running || running | xargs kill -KILL 2>/dev/null
rm -rf "$app" "$new"
mv "$before" "$app"
result "zla $version $why"
open -g -a "$app" --args --after-update "$@"
