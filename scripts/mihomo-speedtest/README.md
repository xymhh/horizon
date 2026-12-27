# Mihomo mainland upload throughput probe

This probe measures a real HTTPS POST from Bero through a selected Mihomo node to an upload receiver. It reports median Mbps and restores the speed-test selector's previous node after the run. It never changes the production `📦 115` group. The Mihomo selector name must contain `测速` as a safety check.

A mainland receiver is required for meaningful mainland upload measurements. The repository includes a small receiver that discards authenticated probe bodies and stores nothing. Publish it only behind HTTPS on a mainland VPS. Keep its service port private and proxy only `/v1/upload` and `/health` through the TLS reverse proxy. `PROBE_TOKEN` must be a long random value supplied in the environment. The default maximum body is 128 MiB.

## Mihomo configuration

Add a dedicated selector and a rule for the receiver hostname. Put the rule before broad domain or final rules. `include-all` includes outbound proxies, while direct routes are excluded.

```yaml
proxy-groups:
  - name: 测速-大陆
    type: select
    include-all: true
    exclude-type: direct

rules:
  - DOMAIN,probe.example.cn,测速-大陆
  # existing rules follow
```

Replace `probe.example.cn` with the receiver's hostname. Do not use the production 115 selector as the speed-test group.

## Receiver

Build and run on the mainland VPS. Bind the host port to loopback and use the server's existing HTTPS reverse proxy.

```sh
docker build -t mihomo-upload-probe scripts/mihomo-speedtest
docker run -d --name mihomo-upload-probe --restart unless-stopped \
  -p 127.0.0.1:8787:8787 \
  -e PROBE_TOKEN \
  mihomo-upload-probe
```

Configure HTTPS reverse proxy to `http://127.0.0.1:8787`. Use `https://probe.example.cn/v1/upload` as the probe URL. The receiver discards uploaded bytes and does not write files.

## Run from Bero's Docker network

Build the probe image on Bero or another Docker host that can reach Mihomo's internal controller and mixed port. Attach the one-off container to `1panel-network`. Supply the controller secret and probe token through the environment, never in shell history or committed files.

Build and run the probe client as a one-off container on Bero’s Docker network:

```sh
docker build -t mihomo-throughput-probe \
  -f scripts/mihomo-speedtest/Dockerfile.probe scripts/mihomo-speedtest

docker run --rm --network 1panel-network \
  -e MIHOMO_SECRET -e UPLOAD_PROBE_TOKEN \
  -e UPLOAD_PROBE_URL='https://probe.example.cn/v1/upload' \
  mihomo-throughput-probe --group '测速-大陆' --mib 32 --repeats 3
```

`MIHOMO_SECRET` is the Mihomo external-controller secret. The probe uses `mihomo:9090` for the controller and `mihomo:7890` for the HTTP proxy by default. Each node gets three 32 MiB uploads. A full run sends about 96 MiB per node. Use a 10–15 second interval between runs and compare evening versus off-peak medians. Avoid testing while CD2 is actively uploading if you want an uncontended line measurement.
