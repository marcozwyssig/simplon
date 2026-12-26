# One proxy per carrier: environments under names (si#1338)

## Decided by Marco (2026-12-25 and 2026-12-26)

- Opt-in per environment. An environment that names no host keeps its port and changes in nothing.
- Port 80 taken when the proxy is set up: the command refuses and names who holds it.
- Allowed networks per name; the proxy turns every other client away.
- A second claim on a name is refused before anything changes, and the message names the holder. `deploy:down` frees it.
- An environment with a name is reachable through the name only. Its own port is closed from outside.
- Traefik, as a stack of its own in Portainer, and HTTPS passed through by name: the product keeps its certificate.

## Measured (Traefik 3.8.3 on this machine, 2026-12-26)

| Question | Answer |
|---|---|
| Does a new route file work without a restart? | yes, within seconds; removing the file gives 404 |
| An unknown name, or the bare address | 404, never some environment |
| Proxy on a bridge network, the app's port on `127.0.0.1` | 502: the proxy cannot reach it |
| Proxy on the host's network, the app's port on `127.0.0.1` | works; the port is closed from the machine's LAN address |
| Allowed networks, proxy on the host's network | 200 from an allowed address, 403 from any other |
| A forged `X-Forwarded-For` | still 403 |
| HTTPS passed through by name, two names on one port | works, each client sees the product's own certificate |
| Allowed networks on a passed-through name | the connection of any other client is closed |
| Port 80 of a name with HTTPS | redirected to `https://<name>/`, path and query kept |
| Port taken | the proxy exits 1; the bind error stands in its log |
| Restart of the proxy | routes are kept (they lie in a volume) |
| One broken route file | every later change is ignored until it is repaired; the old routes go on |

| The way through Portainer's API | works: the stack, reading, writing and removing a route, asking the proxy what it loaded |

Not measured: a client on another machine, and a proxy inside an unprivileged LXC. Both need a real carrier.

## The manifest

```yaml
carriers:
  haus:
    portainer: { url_from: PORTAINER }
    proxy: {}                       # this carrier has the shared proxy

cd:
  environments:
    prod:
      backend: portainer
      carrier: haus
      proxy:
        host: cockpit.lan
        port: 8081                  # HTTP: where the stack listens on the carrier's 127.0.0.1
        # https_port: 8443          # instead of `port:`: HTTPS, passed through; port 80 redirects to it
        networks: [10.0.0.0/24]     # left out: every client, and `deploy:up` says so
```

## What the commands do

- **`deploy:carrier`** deploys the proxy as the stack `simplon-proxy` through Portainer, as a phase of its own after Portainer. The same
  way serves a carrier the kernel made and a Portainer somebody else built, which has no SSH way in. The proxy runs on
  the host's network, restarts by itself, and keeps its routes in a volume. A free port is proved by the proxy
  answering, not by looking first; when it is taken, the message names the container that publishes it, or says that
  no container does. On a carrier made in this very run Portainer's token is new and not in the environment yet: the
  phase says so and asks for a second run.
- **`deploy:up`** first reads the routes: no proxy, or a name held by another product or environment, is refused before
  the stack is touched. Then the stack comes up. Then the kernel reads the port bindings of the stack's containers. A
  `port:` that is published on anything but loopback is red, and no route is written. Then it writes the route and asks
  the proxy whether it has loaded it. The router's name carries a digest of the route, so an older route of the same
  environment cannot pass for the new one. An environment that no longer declares a name has its old one removed.
- **`deploy:down`** removes the environment's own route after the stack is gone, and waits until the proxy no longer
  serves it: with a broken file in the volume it goes on doing so. Without a proxy it warns that the route comes back.
- **`monitor:status`** shows the name, and whether the proxy has loaded it.

A port is claimed like a name. A route whose stack was removed by hand leads to whatever listens on its port next, under
the old name and past the new one's networks, so `deploy:up` refuses a port another route leads to. It also refuses when
the container port behind the name is published to the outside under a second number.

The proxy's stack is always `simplon-proxy`. An exported `PORTAINER_STACK` names an application's stack and never this
one, and an environment that would act on `simplon-proxy` is refused.

One route file per environment, named by product and environment, holding who claims the name. The kernel renders it, so
no manifest value is spliced into text. That matters because one broken file stops every later change for all products.

The port binding stands in the product's compose document (`127.0.0.1:8081:80`). The kernel checks it and does not
rewrite it.

The kernel asks the proxy through Traefik's read-only API, which listens on `127.0.0.1:18079` of the carrier only, from
inside the proxy's container. The dashboard is off.

## Limits, to be said on the site

- The proxy is a single point of failure for the names on a carrier. Environments run on while it is down.
- Two `deploy:up` runs at the same moment can both find a name free. The route is read back after writing, and the
  later one is red.
- Names are resolved by DNS entries made by hand. The proxy holds no certificate: a product that wants HTTPS brings its own.
- Behind a passed-through name the product sees the proxy as the client, not the caller's address.
- A second claim is found per Docker host only. One Portainer with several endpoints has one proxy per endpoint, each a
  carrier of its own; the same name on two of them is decided by DNS.
- The allowed networks see the client's address. Behind another proxy or NAT that is the other machine's address.

## Rejected, with what reopens it

- **Labels on the product's containers** (Traefik's Docker provider): every product would write proxy configuration into
  its compose document, and the proxy would need the Docker socket. Reopen if a stack needs several names per service.
- **Caddy**: passing HTTPS through by name needs a module the official image does not carry, so an image of our own.
  Reopen when the proxy shall hold the certificates of all products.
- **A shared Docker network instead of loopback ports**: each compose document would have to join it. Reopen for a
  product that cannot publish on loopback.
- **Setting the proxy up inside `deploy:up`**: products with different kernel versions would replace each other's proxy.
