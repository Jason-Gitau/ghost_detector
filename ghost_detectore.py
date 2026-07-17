#!/usr/bin/env python3
import time
import logging
from collections import defaultdict
from datetime import datetime

# Scapy imports for Wi-Fi packet parsing
from scapy.all import sniff, Dot11Elt, Dot11ProbeReq, get_if_list
from scapy.error import Scapy_Exception

# Rich imports for the cool terminal UI
from rich.console import Console
from rich.table import Table
from rich.live import Live
from rich.panel import Panel

# OUI Lookup import
from mac_vendor_lookup import MacLookup

# Silence Scapy's verbose warnings
logging.getLogger("scapy.runtime").setLevel(logging.ERROR)
console = Console()

# Initialize the OUI lookup tool
mac_lookup = MacLookup()
oui_cache = {} # Local cache to prevent looking up the same MAC twice

# Dictionary to store our "ghosts"
ghosts = defaultdict(lambda: {"ssids": set(), "last_seen": 0, "vendor": "Unknown"})
capture_stats = {"frames": 0, "probes": 0}

def get_vendor(mac):
    """Looks up the manufacturer, using a local cache for speed."""
    if mac not in oui_cache:
        try:
            oui_cache[mac] = mac_lookup.lookup(mac)
        except Exception:
            # Catches unknown MACs or randomized MACs
            oui_cache[mac] = "👻 Ghost / Randomized"
    return oui_cache[mac]

def packet_handler(pkt):
    """This function runs every time a Wi-Fi packet is captured."""
    capture_stats["frames"] += 1

    if pkt.haslayer(Dot11ProbeReq):
        capture_stats["probes"] += 1
        mac = pkt.addr2 

        if not mac:
            return
        
        # 1. Get the Manufacturer
        vendor = get_vendor(mac)

        # 2. Get the SSID
        ssid = "Hidden/Broadcast"
        if pkt.haslayer(Dot11Elt):
            try:
                raw_ssid = pkt[Dot11Elt].info.decode('utf-8', errors='ignore')
                if raw_ssid and raw_ssid.strip():
                    ssid = raw_ssid
            except Exception:
                pass

        # 3. Update our ghost database
        ghosts[mac]["ssids"].add(ssid)
        ghosts[mac]["last_seen"] = time.time()
        ghosts[mac]["vendor"] = vendor

def build_dashboard():
    """Creates the cool terminal UI."""
    table = Table(title="👻 GHOST DETECTOR: OUI Unmasker 👻", border_style="bright_cyan")
    table.caption = (
        f"mon0 | Captured frames: {capture_stats['frames']} | "
        f"Probe requests: {capture_stats['probes']}"
    )
    
    # Added the Vendor column!
    table.add_column("MAC Address", style="bold bright_green", no_wrap=True, width=18)
    table.add_column("Manufacturer", style="bold bright_blue", no_wrap=True, width=22)
    table.add_column("Hunting for (SSID)", style="bright_yellow", width=30)
    table.add_column("Last Seen", style="bright_magenta", justify="right", width=10)

    current_time = time.time()
    sorted_ghosts = sorted(ghosts.items(), key=lambda x: x[1]["last_seen"], reverse=True)

    for mac, data in sorted_ghosts[:20]: 
        ago = int(current_time - data["last_seen"])
        time_str = f"{ago}s ago" if ago < 60 else f"{ago//60}m ago"
        
        ssids_str = ", ".join(data["ssids"])
        if len(ssids_str) > 28:
            ssids_str = ssids_str[:25] + "..."

        vendor = data["vendor"]
        if len(vendor) > 20:
            vendor = vendor[:17] + "..."

        table.add_row(mac, vendor, ssids_str, time_str)

    return table

def main():
    console.print(Panel.fit("[bold red]Initializing Ghost Detector v2...[/bold red]\nListening on [cyan]mon0[/cyan]. Downloading OUI database if needed...", border_style="red"))
    time.sleep(2)

    if "mon0" not in get_if_list():
        console.print(
            "[bold red]ERROR:[/bold red] Monitor interface [cyan]mon0[/cyan] "
            "does not exist. Create it and bring it up before starting the detector."
        )
        return

    with Live(build_dashboard(), console=console, refresh_per_second=2, screen=True) as live:
        try:
            # A finite timeout returns control to this loop so Rich can redraw the
            # dashboard. A single unbounded sniff() call would capture packets but
            # leave the initially rendered table on screen forever.
            while True:
                sniff(
                    iface="mon0",
                    prn=packet_handler,
                    store=False,
                    timeout=0.5,
                )
                live.update(build_dashboard())
        except KeyboardInterrupt:
            pass
        except PermissionError:
            console.print("[bold red]ERROR:[/bold red] You must run this script with sudo!")
            return
        except (OSError, Scapy_Exception) as exc:
            console.print(f"[bold red]CAPTURE ERROR:[/bold red] {exc}")
            return

if __name__ == "__main__":
    main()
