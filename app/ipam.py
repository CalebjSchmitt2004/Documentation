"""IP Address Management for the vault.

Design notes
------------
**Files, not a database.** Every subnet is a JSON record under
``data/organizations/<org>/subnets/<id>.json`` and its addresses live in a
sibling ``<id>.hosts.json``. That keeps the whole principle of this project —
an AI agent can ``cat`` the IPAM state — and it means a /24 costs one file
rather than 254 records.

**Discovery is port-probe first, ICMP second.** The approach (and the port
list) follows Pulse v0.4's scanner: ICMP is often blocked, so a TCP connect to
a handful of service ports finds far more real devices. No shell is ever
involved: ``socket.create_connection`` only, so there is no injection surface.

**Devices can become configurations.** An address that is in use can be
promoted into a configuration record in the same organization, with the IP,
hostname, MAC and vendor/model carried across and a ``related_ids`` link back,
so the asset shows up in Configurations as well as IPAM.

Statuses mirror Pulse's vocabulary so the two tools describe the same thing.
"""
from __future__ import annotations

import ipaddress
import platform
import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Iterable

from .storage import Store, read_json, write_json
from .utils import iso, utcnow

#: Address states. ``free`` is the only unassigned one.
IP_STATUSES = (
    "free", "device", "vm", "container", "reserved",
    "gateway", "dns", "dhcp", "static", "offline",
)

#: Statuses that count as "in use" on the dashboard.
USED_STATUSES = tuple(s for s in IP_STATUSES if s != "free")

#: Ports probed to decide whether anything is alive. Same list Pulse uses, so
#: both tools find the same devices.
PROBE_PORTS = (80, 443, 22, 445, 8080, 8443, 3389, 53)

#: A /20 is the largest subnet we will materialise: 4094 addresses.
MAX_HOSTS = 4094
MAX_WORKERS = 128

#: Port -> a hint about what kind of device answered.
PORT_HINTS = {
    22: "SSH", 53: "DNS", 80: "HTTP", 443: "HTTPS",
    445: "SMB", 3389: "RDP", 8080: "HTTP-Alt", 8443: "HTTPS-Alt",
}


class SubnetError(ValueError):
    """A subnet definition that cannot be stored."""


# ---------------------------------------------------------------------------
# address maths
# ---------------------------------------------------------------------------
def ip_sort_key(address: str) -> tuple:
    """Sort IPv4 addresses numerically, tolerating junk."""
    try:
        packed = ipaddress.ip_address(str(address))
        return (0, int(packed))
    except ValueError:
        return (1, str(address))


def normalize_network(raw: str) -> ipaddress.IPv4Network:
    """Validate a CIDR string and enforce :data:`MAX_HOSTS`."""
    text = (raw or "").strip()
    if not text:
        raise SubnetError("A network in CIDR form is required, for example 10.0.0.0/24")
    # A bare address has no prefix and would silently become a /32, which is
    # almost never what someone means when they type a subnet.
    if "/" not in text:
        raise SubnetError(
            f"{text!r} needs a prefix length, for example {text}/24"
        )
    try:
        net = ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise SubnetError(f"{text!r} is not a valid network") from None
    if net.version != 4:
        raise SubnetError("Only IPv4 subnets are supported")
    hosts = usable_hosts(net)
    if hosts == 0:
        raise SubnetError("That network has no usable host addresses")
    if hosts > MAX_HOSTS:
        raise SubnetError(
            f"{net} has {hosts:,} hosts; the limit is {MAX_HOSTS:,} (a /20 or smaller)"
        )
    return net


def usable_hosts(net: ipaddress.IPv4Network) -> int:
    return max(0, net.num_addresses - 2) if net.prefixlen < 31 else net.num_addresses


def host_addresses(net: ipaddress.IPv4Network) -> list[str]:
    return [str(h) for h in net.hosts()]


def in_network(address: str, cidr: str) -> bool:
    try:
        return ipaddress.ip_address(address) in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False


def usable_free(net: ipaddress.IPv4Network) -> int:
    """Addresses that could still be handed out."""
    return max(0, usable_hosts(net))


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------
def _probe_ports(host: str, ports: Iterable[int] | None = None,
                 timeout: float = 0.35) -> list[int]:
    """Return the ports on ``host`` that accept a connection."""
    open_ports: list[int] = []
    for port in (ports or PROBE_PORTS):
        try:
            with socket.create_connection((host, int(port)), timeout=timeout):
                open_ports.append(int(port))
        except (OSError, ValueError):
            continue
    return open_ports


def _icmp_alive(host: str, timeout: float = 0.6) -> bool | None:
    """Single ICMP echo via the platform ``ping``. None when ping is missing.

    Only ever invoked with ``shell=False`` and a list argv, so the host string
    is an argument and never interpreted by a shell.
    """
    import shutil
    import subprocess

    binary = shutil.which("ping")
    if not binary:
        return None
    system = platform.system().lower()
    wait = max(1, int(round(timeout)))
    if system == "windows":
        cmd = [binary, "-n", "1", "-w", str(wait * 1000), host]
    elif system == "darwin":
        cmd = [binary, "-c", "1", "-W", str(wait * 1000), host]
    else:
        cmd = [binary, "-c", "1", "-W", str(wait), host]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=wait + 2,
                              shell=False, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.returncode == 0


def discover_host(host: str, *, timeout: float = 0.35,
                  use_icmp: bool = True) -> dict[str, Any]:
    """Is anything alive at ``host``? Port probe first, ICMP as confirmation."""
    ports = _probe_ports(host, timeout=timeout)
    icmp = None
    if use_icmp and not ports:
        icmp = _icmp_alive(host)
    alive = bool(ports) or bool(icmp)
    return {
        "address": host,
        "alive": alive,
        "ports": ports,
        "responded_to": [PORT_HINTS.get(p, str(p)) for p in ports] or
                        (["ICMP"] if icmp else []),
    }


def scan_network(cidr: str, *, max_workers: int = MAX_WORKERS,
                 timeout: float = 0.35, use_icmp: bool = True,
                 progress=None) -> dict[str, dict[str, Any]]:
    """Sweep every usable host of ``cidr``. Never raises on a bad network."""
    try:
        net = normalize_network(cidr)
    except SubnetError:
        return {}
    hosts = host_addresses(net)
    if not hosts:
        return {}

    workers = max(1, min(int(max_workers or MAX_WORKERS), MAX_WORKERS, len(hosts)))
    found: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=workers,
                            thread_name_prefix="ipam-scan") as pool:
        futures = {pool.submit(discover_host, h, timeout=timeout,
                               use_icmp=use_icmp): h for h in hosts}
        for index, future in enumerate(as_completed(futures), start=1):
            try:
                result = future.result()
            except Exception:  # a single host must never abort the sweep
                continue
            found[result["address"]] = result
            if progress and index % 16 == 0:
                progress(index, len(hosts))
    return dict(sorted(found.items(), key=lambda kv: ip_sort_key(kv[0])))


# ---------------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------------
def subnet_dir(store: Store, org_id: str):
    return store.coll_dir(org_id, "networks").parent / "subnets"


def hosts_path(store: Store, org_id: str, subnet_id: str):
    return subnet_dir(store, org_id) / f"{subnet_id}.hosts.json"


class Ipam:
    """Subnet + address persistence on top of the existing file vault."""

    def __init__(self, store: Store):
        self.store = store

    # -- subnets --------------------------------------------------------
    def list_subnets(self, org_id: str) -> list[dict]:
        folder = subnet_dir(self.store, org_id)
        out: list[dict] = []
        if not folder.exists():
            return out
        for path in folder.glob("*.json"):
            if path.name.endswith(".hosts.json"):
                continue
            data = read_json(path)
            if isinstance(data, dict):
                data.setdefault("id", path.stem)
                data.setdefault("organization_id", org_id)
                out.append(data)
        out.sort(key=lambda s: ip_sort_key(str(s.get("network", "")).split("/")[0]))
        return out

    def get_subnet(self, org_id: str, subnet_id: str) -> dict:
        from .storage import NotFound

        data = read_json(subnet_dir(self.store, org_id) / f"{subnet_id}.json")
        if not isinstance(data, dict):
            raise NotFound(f"Subnet {subnet_id} not found")
        data.setdefault("id", subnet_id)
        data.setdefault("organization_id", org_id)
        return data

    def create_subnet(self, org_id: str, network: str, *,
                      name: str = "", vlan: str = "", gateway: str = "",
                      dns: str = "", description: str = "",
                      actor: str = "system", materialise: bool = True,
                      link_network: bool = True) -> dict:
        net = normalize_network(network)
        cidr = str(net)
        for existing in self.list_subnets(org_id):
            if existing.get("network") == cidr:
                raise SubnetError(f"Subnet {cidr} already exists in this organization")

        subnet_id = f"sub_{str(net.network_address).replace('.', '_')}_{net.prefixlen}"
        now = iso()
        record = {
            "id": subnet_id,
            "organization_id": org_id,
            "network": cidr,
            "name": (name or cidr).strip(),
            "vlan": vlan.strip(),
            "gateway": gateway.strip(),
            "dns": dns.strip(),
            "description": description.strip(),
            "usable_hosts": usable_hosts(net),
            "created_at": now,
            "updated_at": now,
            "created_by": actor,
            "updated_by": actor,
            "last_scan_at": "",
            "tags": [],
        }
        folder = subnet_dir(self.store, org_id)
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / f"{subnet_id}.json", record)

        if materialise:
            hosts = [
                {
                    "address": h,
                    "status": self._guess_status(h, record),
                    "hostname": "",
                    "description": "",
                    "ports": [],
                    "responded_to": [],
                    "last_seen": "",
                    "missed_scans": 0,
                    "configuration_id": "",
                }
                for h in host_addresses(net)
            ]
            write_json(hosts_path(self.store, org_id, subnet_id),
                                  {"subnet_id": subnet_id, "hosts": hosts})
        self.store.log_activity(actor, "create", "subnets", subnet_id, org_id,
                                record["name"])

        # A subnet *is* a network: give it a documentation record straight away
        # so the two never drift apart. Imported here rather than at module
        # level because netsync imports back into this module.
        if link_network:
            from .netsync import create_network_for_subnet

            create_network_for_subnet(self.store, org_id, record, actor)
        return record

    @staticmethod
    def _guess_status(address: str, subnet: dict) -> str:
        if subnet.get("gateway") and address == subnet["gateway"]:
            return "gateway"
        if subnet.get("dns") and address in [d.strip() for d in
                                            str(subnet["dns"]).split(",") if d.strip()]:
            return "dns"
        return "free"

    def delete_subnet(self, org_id: str, subnet_id: str, actor: str = "system") -> None:
        self.get_subnet(org_id, subnet_id)
        folder = subnet_dir(self.store, org_id)
        (folder / f"{subnet_id}.json").unlink(missing_ok=True)
        hosts_path(self.store, org_id, subnet_id).unlink(missing_ok=True)
        self.store.log_activity(actor, "delete", "subnets", subnet_id, org_id,
                                subnet_id)

    def update_subnet(self, org_id: str, subnet_id: str, patch: dict,
                      actor: str = "system") -> dict:
        current = self.get_subnet(org_id, subnet_id)
        allowed = {"name", "vlan", "gateway", "dns", "description"}
        updated = {**current, **{k: v for k, v in patch.items() if k in allowed}}
        updated["updated_at"] = iso()
        updated["updated_by"] = actor
        write_json(subnet_dir(self.store, org_id) / f"{subnet_id}.json",
                              updated)
        # keep the Network record that mirrors this subnet in step
        from .netsync import sync_subnet_name_to_network

        sync_subnet_name_to_network(self.store, org_id, updated, actor)
        return updated

    # -- addresses ------------------------------------------------------
    def list_hosts(self, org_id: str, subnet_id: str) -> list[dict]:
        data = read_json(hosts_path(self.store, org_id, subnet_id), {})
        hosts = data.get("hosts", []) if isinstance(data, dict) else []
        return sorted(hosts, key=lambda h: ip_sort_key(h.get("address", "")))

    def _write_hosts(self, org_id: str, subnet_id: str, hosts: list[dict]) -> None:
        write_json(hosts_path(self.store, org_id, subnet_id),
                              {"subnet_id": subnet_id, "hosts": hosts})

    def get_host(self, org_id: str, subnet_id: str, address: str) -> dict | None:
        for host in self.list_hosts(org_id, subnet_id):
            if host.get("address") == address:
                return host
        return None

    def update_host(self, org_id: str, subnet_id: str, address: str,
                    patch: dict, actor: str = "system") -> dict | None:
        hosts = self.list_hosts(org_id, subnet_id)
        allowed = {"status", "hostname", "description", "notes", "owner",
                   "mac", "vendor", "model", "configuration_id"}
        for host in hosts:
            if host.get("address") != address:
                continue
            for key, value in patch.items():
                if key not in allowed:
                    continue
                if key == "status":
                    value = str(value).strip().lower()
                    if value not in IP_STATUSES:
                        raise SubnetError(
                            f"Unknown status {value!r}; expected one of "
                            f"{', '.join(IP_STATUSES)}")
                host[key] = value
            host["updated_at"] = iso()
            self._write_hosts(org_id, subnet_id, hosts)
            return host
        return None

    def release_host(self, org_id: str, subnet_id: str, address: str,
                     actor: str = "system") -> dict | None:
        """Reset an address to free, keeping the row (the grid is materialised)."""
        return self.update_host(org_id, subnet_id, address, {
            "status": "free", "hostname": "", "description": "",
            "owner": "", "mac": "", "vendor": "", "model": "",
            "configuration_id": "",
        }, actor)

    def apply_scan(self, org_id: str, subnet_id: str,
                   results: dict[str, dict], actor: str = "system") -> dict:
        """Fold a scan result into the address table.

        * found + free        -> ``device`` and ``last_seen`` set
        * found + already used -> refresh ``last_seen`` and ports
        * not found + used    -> ``missed_scans`` + 1, ``offline`` after 3 misses
        """
        subnet = self.get_subnet(org_id, subnet_id)
        hosts = self.list_hosts(org_id, subnet_id)
        now = iso()
        found_count = 0
        for host in hosts:
            address = host.get("address", "")
            result = results.get(address)
            if result and result.get("alive"):
                found_count += 1
                host["last_seen"] = now
                host["missed_scans"] = 0
                host["ports"] = result.get("ports", [])
                host["responded_to"] = result.get("responded_to", [])
                if host.get("status", "free") == "free":
                    host["status"] = "device"
                if not host.get("hostname"):
                    host["hostname"] = _reverse_lookup(address)
            elif host.get("status", "free") != "free":
                misses = int(host.get("missed_scans", 0)) + 1
                host["missed_scans"] = misses
                if misses >= 3:
                    host["status"] = "offline"
        self._write_hosts(org_id, subnet_id, hosts)
        subnet["last_scan_at"] = now
        subnet["updated_at"] = now
        subnet["last_scan_found"] = found_count
        write_json(subnet_dir(self.store, org_id) / f"{subnet_id}.json",
                              subnet)
        self.store.log_activity(actor, "scan", "subnets", subnet_id, org_id,
                                f"{subnet.get('name')} ({found_count} up)")
        return {"found": found_count, "total": len(hosts), "scanned_at": now}

    # -- statistics -----------------------------------------------------
    def subnet_stats(self, org_id: str, subnet_id: str) -> dict:
        subnet = self.get_subnet(org_id, subnet_id)
        hosts = self.list_hosts(org_id, subnet_id)
        counts: dict[str, int] = {}
        for host in hosts:
            status = host.get("status", "free")
            counts[status] = counts.get(status, 0) + 1
        total = len(hosts)
        used = total - counts.get("free", 0)
        return {
            "total": total,
            "used": used,
            "free": counts.get("free", 0),
            "percent": round((used / total) * 100, 1) if total else 0.0,
            "counts": counts,
            "subnet": subnet,
        }

    def overview(self, org_id: str) -> dict:
        """Dashboard summary across every subnet in an organization."""
        subnets = self.list_subnets(org_id)
        totals = {"subnets": len(subnets), "addresses": 0, "used": 0,
                  "free": 0, "devices": 0}
        per_subnet = []
        for subnet in subnets:
            stats = self.subnet_stats(org_id, subnet["id"])
            totals["addresses"] += stats["total"]
            totals["used"] += stats["used"]
            totals["free"] += stats["free"]
            totals["devices"] += stats["counts"].get("device", 0)
            per_subnet.append({**subnet, "stats": stats})
        totals["percent"] = (
            round((totals["used"] / totals["addresses"]) * 100, 1)
            if totals["addresses"] else 0.0
        )
        return {"totals": totals, "subnets": per_subnet}


def _reverse_lookup(address: str) -> str:
    try:
        return socket.gethostbyaddr(address)[0]
    except (OSError, ValueError):
        return ""
