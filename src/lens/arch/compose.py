"""docker-compose files: infra services (databases, caches, queues, storage) and which package each service runs."""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

from ..files import SKIP_PATH, line_of

INFRA = [  # (image pattern, kind, label, scheme, env/host hints)
    (r"mongo(?!-express)", "store", "MongoDB", "mongodb", r"mongodb(\+srv)?://|MONGO(DB)?_(URI|URL|HOST)"),
    (r"postgres|postgis|timescale", "store", "PostgreSQL", "postgres", r"postgres(ql)?://|PG(HOST|_HOST)|POSTGRES_(HOST|URL)|DATABASE_URL"),
    (r"mysql|mariadb", "store", "MySQL", "mysql", r"mysql://|MYSQL_(HOST|URL)"),
    (r"redis(?!-commander)|valkey|dragonfly|keydb", "cache", "Redis", "redis", r"rediss?://|REDIS_(URL|HOST)|VALKEY_(URL|HOST)"),
    (r"rabbitmq", "queue", "RabbitMQ", "AMQP", r"amqps?://|RABBITMQ_(URL|HOST)|AMQP_URL"),
    (r"kafka|redpanda", "queue", "Kafka", "Kafka", r"KAFKA_(BROKERS|BOOTSTRAP)|bootstrap[._]servers"),
    (r"nats", "queue", "NATS", "NATS", r"nats://|NATS_URL"),
    (r"minio(?!-client)|localstack", "storage", "MinIO", "S3", r"S3_ENDPOINT|MINIO_(ENDPOINT|URL|HOST)|AWS_ENDPOINT_URL"),
    (r"elasticsearch|opensearch", "store", "Search", "HTTP", r"ELASTIC(SEARCH)?_(URL|HOST)|OPENSEARCH_(URL|HOST)"),
    (r"clickhouse", "store", "ClickHouse", "HTTP", r"CLICKHOUSE_(URL|HOST)"),
]
TOOLING = re.compile(r"commander|mongo-express|adminer|pgadmin|(^|/)mc(:|$)|minio-client|mailhog|mailpit|portainer|grafana|prometheus|jaeger")


def compose_files(root: Path) -> list[Path]:
    out = []
    for pat in ("docker-compose*.y*ml", "compose*.y*ml", "*/docker-compose*.y*ml", "*/compose*.y*ml", "*/*/docker-compose*.y*ml"):
        out += [p for p in root.glob(pat) if not SKIP_PATH.search(str(p.relative_to(root)))]
    return sorted(set(out))


def read_compose(root: Path, pkgs: list[dict]) -> list[dict]:
    infra: dict[str, dict] = {}
    by_dir = {p["dir"]: p for p in pkgs}
    for cf in compose_files(root):
        rel = str(cf.relative_to(root))
        try:
            data = yaml.safe_load(cf.read_text()) or {}
        except yaml.YAMLError:
            continue
        for name, svc in (data.get("services") or {}).items():
            if not isinstance(svc, dict):
                continue
            image = str(svc.get("image", ""))
            build = svc.get("build")
            ctx = build.get("context") if isinstance(build, dict) else build
            ev = {"file": rel, "line": line_of(cf, f"{name}:"), "text": f"{name}: {image or 'build ' + str(ctx)}"}
            # A service built from a workspace package, or running its image, is that package.
            owner = None
            if ctx:
                d = os.path.normpath(os.path.join(os.path.dirname(rel), str(ctx)))
                owner = by_dir.get(d)
            if not owner:
                owner = next((p for p in pkgs if p["dir"] != "." and (Path(p["dir"]).name in image.split("/")[-1] or Path(p["dir"]).name == name)), None)
            if not owner and os.path.dirname(rel) in by_dir and not any(re.search(pat, image or name) for pat, *_ in INFRA):
                owner = by_dir[os.path.dirname(rel)]
            if owner:
                owner["evidence"].append(ev)
                owner.setdefault("services", []).append(name)
                for p_ in svc.get("ports") or []:
                    m_ = re.findall(r"\d{2,5}", str(p_).split("/")[0])
                    if m_ and not owner.get("port"):
                        owner["port"] = int(m_[0])
                        owner["evidence"].append({**ev, "text": f"{name}: ports {p_}"})
                continue
            if TOOLING.search(image) or name.endswith("-init") or name.endswith("_init"):
                continue
            for pat, kind, label, scheme, hints in INFRA:
                if re.search(pat, image or name, re.I):
                    key = re.sub(r"[^a-z0-9]+", "-", label.lower())
                    ports = [str(p).split(":")[-2] if str(p).count(":") >= 1 else str(p) for p in (svc.get("ports") or [])]
                    ports = [re.sub(r"\D", "", p) for p in ports if re.sub(r"\D", "", p)]
                    n = infra.setdefault(key, {"id": key, "label": label, "kind": kind, "scheme": scheme, "hints": hints,
                                                "ports": [], "names": [], "evidence": []})
                    n["evidence"].append(ev)
                    n["names"].append(name)
                    n["ports"] += [p for p in ports if p not in n["ports"]]
                    break
    for n in infra.values():
        n["sub"] = f"{n['scheme']} :{n['ports'][0]}" if n["ports"] else n["scheme"]
    return list(infra.values())
