"""Read-only VPS sampler; never queries Oracle or prints addresses/session data."""

import json
import subprocess
import time
from datetime import UTC, datetime


def service_properties(name):
    output = subprocess.check_output(
        [
            "systemctl",
            "show",
            name,
            "-p",
            "MainPID",
            "-p",
            "MemoryCurrent",
            "-p",
            "NRestarts",
        ],
        text=True,
    )
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


for sample in range(7):
    api = service_properties("oracle-manager")
    nginx = service_properties("nginx")
    with open("/proc/meminfo") as file:
        memory = {line.split(":")[0]: int(line.split()[1]) for line in file}
    sockets = subprocess.check_output(["ss", "-tnp", "state", "established"], text=True)
    oracle_connections = sum(
        f"pid={api['MainPID']}," in line and "127.0.0.1:1521" in line
        for line in sockets.splitlines()
    )
    print(
        json.dumps(
            {
                "utc": datetime.now(UTC).isoformat(),
                "available_kib": memory["MemAvailable"],
                "swap_used_kib": memory["SwapTotal"] - memory["SwapFree"],
                "api_bytes": int(api["MemoryCurrent"]),
                "nginx_bytes": int(nginx["MemoryCurrent"]),
                "api_restarts": int(api["NRestarts"]),
                "api_oracle_tcp_connections": oracle_connections,
            }
        ),
        flush=True,
    )
    if sample < 6:
        time.sleep(10)
