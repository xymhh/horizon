#!/usr/bin/env python3
"""Compare real HTTP upload throughput through Mihomo selector members."""
from __future__ import annotations

import argparse
import json
import os
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


class ProbeError(RuntimeError):
    pass


class MihomoController:
    def __init__(self, base_url: str, secret: str = "", timeout: float = 10):
        self.base_url = base_url.rstrip("/")
        self.secret = secret
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.secret:
            headers["Authorization"] = f"Bearer {self.secret}"
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if response.status == 204:
                    return None
                body = response.read()
                return json.loads(body) if body else None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ProbeError(f"Mihomo controller request failed ({type(exc).__name__})") from exc

    def get_selector(self, group: str) -> dict[str, Any]:
        if "测速" not in group:
            raise ProbeError("group name must contain 测速 to protect production proxy groups")
        encoded = urllib.parse.quote(group, safe="")
        result = self.request("GET", f"/proxies/{encoded}")
        if not isinstance(result, dict) or str(result.get("type", "")).casefold() != "selector":
            raise ProbeError("the requested Mihomo group is missing or is not a selector")
        return result

    def select(self, group: str, node: str) -> None:
        encoded = urllib.parse.quote(group, safe="")
        self.request("PUT", f"/proxies/{encoded}", {"name": node})


@dataclass
class Measurement:
    node: str
    mib: int
    seconds: float

    @property
    def mbps(self) -> float:
        return self.mib * 1024 * 1024 * 8 / self.seconds / 1_000_000


def upload_once(endpoint: str, proxy_url: str, token: str, payload: bytes, timeout: float) -> float:
    if urllib.parse.urlsplit(endpoint).scheme.lower() != "https":
        raise ProbeError("upload endpoint must use HTTPS")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    headers = {
        "Content-Type": "application/octet-stream",
        "Content-Encoding": "identity",
        "Content-Length": str(len(payload)),
        "Cache-Control": "no-store",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
    started = time.monotonic()
    try:
        with opener.open(request, timeout=timeout) as response:
            response.read(4096)
            if not 200 <= response.status < 300:
                raise ProbeError(f"upload endpoint returned HTTP {response.status}")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ProbeError(f"upload failed ({type(exc).__name__})") from exc
    return time.monotonic() - started


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measure real upload throughput through each Mihomo node.")
    parser.add_argument("--controller", default=os.getenv("MIHOMO_API_URL", "http://mihomo:9090"))
    parser.add_argument("--proxy", default=os.getenv("MIHOMO_PROXY_URL", "http://mihomo:7890"))
    parser.add_argument("--group", default=os.getenv("MIHOMO_GROUP", "测速-大陆"))
    parser.add_argument("--endpoint", default=os.getenv("UPLOAD_PROBE_URL", ""), help="HTTPS upload receiver URL")
    parser.add_argument("--token", default=os.getenv("UPLOAD_PROBE_TOKEN", ""))
    parser.add_argument("--mib", type=int, default=32, help="payload per round, 1..128 MiB")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--node", action="append", help="test only this node; may be repeated")
    args = parser.parse_args()
    if not args.endpoint:
        parser.error("--endpoint or UPLOAD_PROBE_URL is required")
    if not 1 <= args.mib <= 128:
        parser.error("--mib must be between 1 and 128")
    if not 1 <= args.repeats <= 5:
        parser.error("--repeats must be between 1 and 5")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    return args


def main() -> int:
    args = parse_args()
    controller = MihomoController(args.controller, os.getenv("MIHOMO_SECRET", ""))
    try:
        selector = controller.get_selector(args.group)
        nodes = selector.get("all")
        if not isinstance(nodes, list):
            raise ProbeError("selector response did not include node names")
        nodes = [str(node) for node in nodes if str(node).upper() not in {"DIRECT", "REJECT", "PASS", "COMPATIBLE"}]
        if args.node:
            requested = set(args.node)
            unknown = requested.difference(nodes)
            if unknown:
                raise ProbeError("one or more requested nodes are not members of the speed-test group")
            nodes = [node for node in nodes if node in requested]
        if not nodes:
            raise ProbeError("speed-test selector has no proxy nodes")
        original = str(selector.get("now") or "")
        payload = os.urandom(args.mib * 1024 * 1024)
        measurements: dict[str, list[Measurement]] = {node: [] for node in nodes}
        failures: dict[str, list[str]] = {node: [] for node in nodes}
        try:
            for node in nodes:
                print(f"Testing {node}", flush=True)
                controller.select(args.group, node)
                for index in range(args.repeats):
                    try:
                        seconds = upload_once(args.endpoint, args.proxy, args.token, payload, args.timeout)
                        measurement = Measurement(node, args.mib, seconds)
                        measurements[node].append(measurement)
                        print(f"  round {index + 1}: {measurement.mbps:.2f} Mbps ({seconds:.1f}s)", flush=True)
                    except ProbeError as exc:
                        failures[node].append(str(exc))
                        print(f"  round {index + 1}: failed ({exc})", flush=True)
        finally:
            if original and original in nodes:
                controller.select(args.group, original)
        print("\nSummary (median upload throughput)")
        for node in nodes:
            rates = [item.mbps for item in measurements[node]]
            if rates:
                print(f"{node}\t{statistics.median(rates):.2f} Mbps\t{len(rates)}/{args.repeats} ok")
            else:
                print(f"{node}\tfailed\t0/{args.repeats} ok")
        return 0 if any(measurements.values()) else 2
    except ProbeError as exc:
        print(f"error: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
