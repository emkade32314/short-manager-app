"""Pod jakim adresem telefon i drugi komputer znajdą tego Maca."""
import ipaddress
import re
import subprocess

TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
COMMANDS = {"ifconfig": ["ifconfig"], "scutil": ["scutil", "--get", "LocalHostName"]}


def _run(name):
    done = subprocess.run(COMMANDS[name], capture_output=True, text=True)
    return done.stdout


def addresses(port, run=_run):
    """Adresy do wpisania na telefonie, od najwygodniejszego. Tailscale jest pierwszy, bo działa też poza domem."""
    anywhere, home, card = [], [], ""
    for line in run("ifconfig").splitlines():
        if found := re.match(r"(\w+):", line):
            card = found[1]
        elif found := re.match(r"\s+inet (\S+)", line):
            address = ipaddress.ip_address(found[1])
            if address in TAILSCALE:
                anywhere.append(str(address))
            elif card.startswith("en") and address.is_private and not address.is_link_local:
                home.append(str(address))
    name = run("scutil").strip()
    if home and name:
        home.insert(0, f"{name}.local")
    places = ["W domu", *["W domu, gdy poprzedni nie działa"] * len(home)]
    return [{"place": place, "url": f"http://{host}:{port}"}
            for place, host in [*(("Wszędzie, gdy urządzenie ma włączony Tailscale", a) for a in anywhere), *zip(places, home)]]


def own_name(host):
    """Czy nagłówek Host to adres z domowej sieci, a nie obca domena, która tylko na niego wskazuje."""
    name = re.sub(r":\d+$", "", host).lower()
    try:
        address = ipaddress.ip_address(name)
        return address.is_private or address in TAILSCALE
    except ValueError:
        return re.fullmatch(r"[a-z0-9-]+|([a-z0-9-]+\.)+(local|ts\.net)", name) is not None
