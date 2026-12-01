"""Read-only client for the Docker API, reached through the socket proxy.

Only GET requests are ever made. The proxy also refuses everything but GET,
so this is a second lock on the same door.
"""
import os
import re
import struct

import httpx

BASE = os.environ.get("DOCKER_API", "http://docker-proxy:2375")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
SECRET_KEY_RE = re.compile(
    r"(pass|pin|secret|token|key|auth|cred|cookie|session|private|salt|dsn|url|uri|conn|vapid)", re.I
)
MAX_LOG_LINES = 500
MAX_LOG_CHARS = 60_000

_client = httpx.Client(base_url=BASE, timeout=20.0)


class DockerError(Exception):
    pass


def _get(path: str, **params):
    try:
        r = _client.get(path, params=params or None)
    except httpx.HTTPError as e:
        raise DockerError(f"Could not reach the Docker proxy: {e.__class__.__name__}") from e
    if r.status_code == 403:
        raise DockerError("The Docker proxy refused this request (read-only mode).")
    if r.status_code == 404:
        raise DockerError("Not found.")
    if r.status_code >= 400:
        raise DockerError(f"Docker answered HTTP {r.status_code}.")
    return r


def check_name(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise DockerError("That is not a valid container name or id.")
    return name


def redact_env(env: list[str]) -> list[str]:
    out = []
    for item in env or []:
        k, _, v = item.partition("=")
        out.append(f"{k}=<hidden>" if SECRET_KEY_RE.search(k) and v else item)
    return out


def containers(all_: bool = True) -> list[dict]:
    rows = _get("/containers/json", all=1 if all_ else 0).json()
    return [
        {
            "name": (c.get("Names") or ["?"])[0].lstrip("/"),
            "id": c["Id"][:12],
            "image": c.get("Image"),
            "state": c.get("State"),
            "status": c.get("Status"),
            "ports": sorted(
                {f"{p.get('PublicPort')}->{p.get('PrivatePort')}/{p.get('Type')}" for p in c.get("Ports", []) if p.get("PublicPort")}
            ),
            "compose_project": (c.get("Labels") or {}).get("com.docker.compose.project"),
        }
        for c in rows
    ]


def inspect(name: str) -> dict:
    d = _get(f"/containers/{check_name(name)}/json").json()
    cfg, host, st = d.get("Config", {}), d.get("HostConfig", {}), d.get("State", {})
    return {
        "name": d.get("Name", "").lstrip("/"),
        "image": cfg.get("Image"),
        "created": d.get("Created"),
        "state": {k: st.get(k) for k in ("Status", "Running", "Restarting", "ExitCode", "StartedAt", "FinishedAt", "OOMKilled")},
        "health": (st.get("Health") or {}).get("Status"),
        "restart_policy": (host.get("RestartPolicy") or {}).get("Name"),
        "privileged": host.get("Privileged"),
        "network_mode": host.get("NetworkMode"),
        "env": redact_env(cfg.get("Env")),
        "mounts": [
            {"type": m.get("Type"), "source": m.get("Source"), "dest": m.get("Destination"), "rw": m.get("RW")}
            for m in d.get("Mounts", [])
        ],
        "ports": host.get("PortBindings"),
        "labels": {k: v for k, v in (cfg.get("Labels") or {}).items() if k.startswith("com.docker.compose")},
    }


def logs(name: str, tail: int = 100) -> str:
    name = check_name(name)
    tail = max(1, min(int(tail), MAX_LOG_LINES))
    tty = bool(_get(f"/containers/{name}/json").json().get("Config", {}).get("Tty"))
    raw = _get(f"/containers/{name}/logs", stdout=1, stderr=1, tail=tail, timestamps=1).content
    if tty:
        text = raw.decode("utf-8", "replace")
    else:
        parts, i = [], 0
        while i + 8 <= len(raw):
            size = struct.unpack(">I", raw[i + 4 : i + 8])[0]
            parts.append(raw[i + 8 : i + 8 + size].decode("utf-8", "replace"))
            i += 8 + size
        text = "".join(parts)
    return text[-MAX_LOG_CHARS:]


def stats(name: str) -> dict:
    s = _get(f"/containers/{check_name(name)}/stats", stream="false").json()
    cpu, pre = s.get("cpu_stats", {}), s.get("precpu_stats", {})
    cpu_delta = cpu.get("cpu_usage", {}).get("total_usage", 0) - pre.get("cpu_usage", {}).get("total_usage", 0)
    sys_delta = cpu.get("system_cpu_usage", 0) - pre.get("system_cpu_usage", 0)
    ncpu = cpu.get("online_cpus") or 1
    mem = s.get("memory_stats", {})
    used = mem.get("usage", 0) - mem.get("stats", {}).get("inactive_file", 0)
    return {
        "cpu_percent": round(cpu_delta / sys_delta * ncpu * 100, 2) if sys_delta > 0 else 0.0,
        "memory_used_mb": round(used / 1_048_576, 1),
        "memory_limit_mb": round(mem.get("limit", 0) / 1_048_576, 1),
        "pids": s.get("pids_stats", {}).get("current"),
    }


def disk() -> dict:
    d = _get("/system/df").json()
    mb = lambda n: round((n or 0) / 1_048_576, 1)
    return {
        "images_mb": mb(sum(i.get("Size", 0) for i in d.get("Images", []))),
        "containers_mb": mb(sum(c.get("SizeRw", 0) or 0 for c in d.get("Containers", []))),
        "volumes_mb": mb(sum((v.get("UsageData") or {}).get("Size", 0) or 0 for v in d.get("Volumes", []))),
        "build_cache_mb": mb(sum(b.get("Size", 0) for b in d.get("BuildCache", []) or [])),
    }


def images() -> list[dict]:
    return [
        {"tags": i.get("RepoTags"), "id": i["Id"][7:19], "size_mb": round(i.get("Size", 0) / 1_048_576, 1), "containers": i.get("Containers")}
        for i in _get("/images/json").json()
    ]


def volumes() -> list[dict]:
    return [
        {"name": v["Name"], "driver": v.get("Driver"), "mountpoint": v.get("Mountpoint")}
        for v in (_get("/volumes").json().get("Volumes") or [])
    ]


def networks() -> list[dict]:
    return [
        {"name": n["Name"], "driver": n.get("Driver"), "scope": n.get("Scope"), "internal": n.get("Internal")}
        for n in _get("/networks").json()
    ]
