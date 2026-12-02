#!/usr/bin/env python3
"""
Nightly Match Monitor - Captures metrics during evening match hours
Designed to run every 10 minutes via cron on the data server (7 PM - 1 AM ET)
Logs to /var/log/ktp-nightly-monitor/

Cron schedule (add to data server):
  */10 19-23 * * * /usr/bin/python3 /opt/ktp-monitoring/nightly_match_monitor.py
  */10 0 * * * /usr/bin/python3 /opt/ktp-monitoring/nightly_match_monitor.py

Usage: python3 nightly_match_monitor.py [--test]
"""

import paramiko
import json
import os
import sys
from datetime import datetime
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from ktp_hostkeys import pinned_host_key_policy  # noqa: E402

# Server configurations
# Repointed to the live fleet 2026-08-09. This had monitored two DECOMMISSIONED
# VPS hosts (<ATL_VPS_GAME_IP> / <DAL_VPS_GAME_IP>) and had been erroring on every run
# for at least three weeks. Those addresses have since been reassigned — the old
# Dallas IP now answers with a different host key — so the failures were never a
# credential problem, which is how they were first misread.
#
# ram_mb is measured MemTotal, not nominal: it is the denominator for the memory
# percentages, so a wrong value here silently skews the numbers rather than
# failing. Re-measure if a host is rebuilt.
SERVERS = [
    {'host': '74.91.121.9',     'name': 'Atlanta',  'ram_mb': 32055},
    {'host': '74.91.126.55',    'name': 'Dallas',   'ram_mb': 32054},
    {'host': '66.163.114.109',  'name': 'Denver',   'ram_mb': 15964},
    {'host': '74.91.123.64',    'name': 'NewYork',  'ram_mb': 32055},
    {'host': '172.238.176.101', 'name': 'Chicago',  'ram_mb': 7941},
]

SSH_USER = 'dodserver'

LOG_DIR = '/var/log/ktp-nightly-monitor'

def get_server_metrics(ssh):
    """Collect metrics from a connected server"""
    metrics = {}

    # Get Netdata CPU data (last 10 minutes average for less granular monitoring)
    stdin, stdout, stderr = ssh.exec_command(
        "curl -s 'http://localhost:19999/api/v1/data?chart=system.cpu&after=-600&points=1&group=average&format=json'"
    )
    cpu_json = stdout.read().decode()
    if cpu_json:
        try:
            cpu_data = json.loads(cpu_json)
            labels = cpu_data.get('labels', [])
            if cpu_data['data']:
                row = cpu_data['data'][0]
                for i, label in enumerate(labels):
                    if label != 'time' and i < len(row):
                        metrics[f'cpu_{label}'] = row[i] if row[i] else 0
                metrics['cpu_total'] = sum(v for v in row[1:] if v)
        except json.JSONDecodeError:
            metrics['cpu_error'] = 'Failed to parse CPU data'

    # Get RAM data
    stdin, stdout, stderr = ssh.exec_command(
        "curl -s 'http://localhost:19999/api/v1/data?chart=system.ram&after=-600&points=1&group=average&format=json'"
    )
    ram_json = stdout.read().decode()
    if ram_json:
        try:
            ram_data = json.loads(ram_json)
            if ram_data['data']:
                row = ram_data['data'][0]
                metrics['ram_free'] = row[1] if row[1] else 0
                metrics['ram_used'] = row[2] if row[2] else 0
        except json.JSONDecodeError:
            metrics['ram_error'] = 'Failed to parse RAM data'

    # Get load average
    stdin, stdout, stderr = ssh.exec_command("cat /proc/loadavg")
    loadavg = stdout.read().decode().strip().split()
    if loadavg:
        metrics['load_1m'] = float(loadavg[0])
        metrics['load_5m'] = float(loadavg[1])
        metrics['load_15m'] = float(loadavg[2])

    # Get per-server process stats
    stdin, stdout, stderr = ssh.exec_command(
        "ps -eo pid,%cpu,%mem,rss,args | grep hlds_linux | grep -v grep"
    )
    processes = stdout.read().decode().strip().split('\n')
    server_stats = []
    for proc in processes:
        if proc:
            parts = proc.split()
            if len(parts) >= 4:
                # Find port number
                port = 'unknown'
                for p in parts:
                    if p.startswith('270') and p.isdigit():
                        port = p
                        break
                server_stats.append({
                    'port': port,
                    'cpu': float(parts[1]),
                    'mem': float(parts[2]),
                    'rss_kb': int(parts[3])
                })
    metrics['game_servers'] = server_stats
    metrics['server_count'] = len(server_stats)

    # Get UDP errors
    stdin, stdout, stderr = ssh.exec_command("cat /proc/net/snmp | grep 'Udp:' | tail -1")
    udp_line = stdout.read().decode().strip()
    if udp_line:
        parts = udp_line.split()
        metrics['udp_rcvbuf_errors'] = int(parts[5]) if len(parts) > 5 else 0

    return metrics

def collect_all_metrics():
    """Collect metrics from all servers"""
    timestamp = datetime.now()
    all_metrics = {
        'timestamp': timestamp.isoformat(),
        'epoch': int(timestamp.timestamp()),
        'servers': {}
    }

    for server in SERVERS:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(pinned_host_key_policy())

        try:
            # Key auth, not a password: root@data already holds a key the fleet
            # accepts, so there is no credential to go stale here and none to
            # hardcode. The old password literal was removed with this change.
            ssh.connect(server['host'], username=SSH_USER, timeout=10,
                        look_for_keys=True, allow_agent=False)
            metrics = get_server_metrics(ssh)
            metrics['ram_total_mb'] = server['ram_mb']
            all_metrics['servers'][server['name']] = metrics
            ssh.close()
        except Exception as e:
            all_metrics['servers'][server['name']] = {'error': str(e)}

    return all_metrics

def write_log(metrics, log_dir):
    """Write metrics to daily log file"""
    date_str = datetime.now().strftime('%Y-%m-%d')
    log_file = os.path.join(log_dir, f'nightly-monitor-{date_str}.jsonl')

    with open(log_file, 'a') as f:
        f.write(json.dumps(metrics) + '\n')

    return log_file

def print_summary(metrics):
    """Print human-readable summary"""
    print(f"\n=== Nightly Match Monitor - {metrics['timestamp']} ===\n")

    for name, data in metrics['servers'].items():
        if 'error' in data:
            print(f"{name}: ERROR - {data['error']}")
            continue

        steal = data.get('cpu_steal', 0)
        cpu_total = data.get('cpu_total', 0)
        ram_used = data.get('ram_used', 0)
        ram_total = data.get('ram_total_mb', 1)
        load = data.get('load_1m', 0)
        server_count = data.get('server_count', 0)
        udp_errors = data.get('udp_rcvbuf_errors', 0)

        steal_warning = " << HIGH" if steal > 10 else ""

        print(f"{name}:")
        print(f"  CPU: {cpu_total:.1f}% total, {steal:.1f}% steal{steal_warning}")
        print(f"  RAM: {ram_used:.0f}MB / {ram_total}MB ({ram_used/ram_total*100:.1f}%)")
        print(f"  Load: {load:.2f}")
        print(f"  Game Servers: {server_count}")
        print(f"  UDP Errors: {udp_errors}")

        if data.get('game_servers'):
            total_cpu = sum(s['cpu'] for s in data['game_servers'])
            print(f"  Server CPU Total: {total_cpu:.1f}%")
        print()

def main():
    test_mode = '--test' in sys.argv

    metrics = collect_all_metrics()

    if test_mode:
        print_summary(metrics)
        print("Test mode - not writing to log")
        print(f"\nRaw metrics:\n{json.dumps(metrics, indent=2)}")
    else:
        # Ensure log directory exists
        os.makedirs(LOG_DIR, exist_ok=True)
        log_file = write_log(metrics, LOG_DIR)
        print(f"Logged to {log_file}")

        # Also print summary for cron email
        print_summary(metrics)

if __name__ == '__main__':
    main()
