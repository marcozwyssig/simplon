# One Nexus for the network (si#1393), and what the rest of M4.3 needs from it

The decisions were taken on 2026-12-27; steps 1 to 5 are built (`adapters/carriernexus.py`, `nexusapi.py`,
`nexusclient.py`), and "Changed while building" says where they differ from this text. Sources were read on 2026-12-27 and are listed at the end as [S1] and so on. "Measured"
means measured on that day with the real image, before its licence was accepted.

## Decided before this document

- There is no Nexus server in the network. simplon deploys it, as it deploys a Portainer carrier or a stack.
- Checksums stay in the manifest, whatever serves the bytes.
- Addresses and names come from the estate repository and are never defaults.
- What is missing is absent and said, never faked.
- New things are modelled in firn.
- The maintainer accepts the licence in person. simplon never does it.

## Recommendation

- **What:** Nexus Repository Community Edition 3.99.2, pinned by digest, with a PostgreSQL beside it.
- **Where:** the stack `simplon-nexus` on a machine of its own on Proxmox, made by `deploy:carrier`. The machine's disk is
  the size limit.
- **What it holds:** copies of public packages only. Nothing is published to it, so it needs no backup.
- **How it is found:** one variable per machine, `DELIVERY_NEXUS_URL`. A product writes nothing.
- **When it is down:** a build says so once and loads from the internet.

## Decided on 2026-12-27

| # | Decision | What reopens it |
|---|---|---|
| 1 | Nexus with its licence. The maintainer accepts it in person when the server is set up | a change of the licence or of the telemetry terms, or a limit of the edition reached twice |
| 2 | Nexus unreachable: load from the internet and say so clearly | a fresh machine (si#1392) found loading from the internet unnoticed |
| 3 | Cleanup through the public task API | a version whose task list no longer has "delete unused components" |
| 4 | A machine of its own | none seen; a stack beside others works and warns |
| 5 | The estate repository declares it | a second network, which gets a server and a repository of its own |
| 6 | Changed the same day: over plain HTTP only what the checkout verifies itself. Everything else over HTTPS, or from the internet. See "What may come over HTTP" | a client that cannot do HTTPS |
| 7 | Products declare nothing | a product that must not load through the server although its machine does |
| 8 | PostgreSQL | Sonatype supports another database in a container |

### What may come over HTTP (decision 6, changed on 2026-12-27)

The first form of decision 6 allowed HTTP for every public package. What changed it: a tool that does not check what it loads
would then rest on the network alone, and what it loads is run. So over plain HTTP a client uses the server only when the checkout holds the
checksums. Otherwise it loads from the internet as before, and one line says why: "needs HTTPS or hashes". Over HTTPS every client may use
it. No client is ever told to trust a host or to skip a certificate.

| Client | Over HTTP | What the checkout has to hold |
|---|---|---|
| `build:fetch` | yes | the sha256 in the manifest, which is required |
| pip | no | hashes for every package; no install of the kernel has them. si#1403 opens this |
| npm | no (changed with si#1054) | a lock file with `integrity` would do for `npm ci`, but not for an install script or a git dependency |
| Gradle | no (changed with si#1054) | `gradle/verification-metadata.xml` would do, but options, properties and trusted entries can take its check away |
| Maven | no | the project has no such file for the kernel to read; the checksums Maven compares come from the same server |
| NuGet | no (changed with si#1054) | `packages.lock.json` holds a `contentHash` for each package and nothing about the packs the SDK loads by itself |
| An image the kernel pulls | by digest only | the digest beside the name |
| BuildKit `mirrors`, dockerd `registry-mirrors` | no | nothing would do: the setting holds for a whole registry, so a name with a tag would be asked there too |
| uv | not decided | `uv.lock` holds hashes; how it reacts to another index is not measured |

pip is built this way, and npm, Maven, Gradle and NuGet since si#1054 (`tasks/packageserver.py`). A first form of si#1054 let `npm ci` and Gradle through over
HTTP when the checkout held a hash of everything. It was taken out again: the exceptions were more than the rule, and the network's server speaks HTTPS. What
would reopen it: a server that cannot have a certificate.

### HTTPS from the start: decided on 2026-12-27

Way (a): a public name with a certificate from Let's Encrypt, proven by an entry in the name's DNS zone. The other two were an own
authority (its certificate would have to be on every machine, in every container and in the stores of Java and Node) and a certificate
made elsewhere (a person has to think of it, or it runs out). What reopens the choice: no domain, or a provider Traefik does not know.

Built first as a second Traefik in the Nexus stack, and changed the same day: one proxy per carrier does HTTPS for everything on it (si#1408), so the
server is one more name behind `CarrierProxy` and publishes its port on the carrier's 127.0.0.1 only.

- `host` is required and the carrier must say `proxy: certificates:`, so there is no way to set up a server that speaks HTTP. `dns_provider` and
  `dns_variables` are Traefik's own words; the kernel has no list.
- The token is a value of the proxy's stack in Portainer and stands in no document. The certificates are on a volume of their own.
- `sniStrict`: without its certificate a name refuses the connection. In the moment between its start and its reading of that setting Traefik shows
  a certificate of its own making (measured on 3.8.3); the kernel reads the stored one and not the shown one.
- Traefik tries again only when it starts or when a route is new (measured), so a route without its certificate is struck and the next run
  writes it again.
- `staging: true` asks Let's Encrypt's staging side and keeps those certificates in a file of their own.
- The proxy waits (`wait:`, 60 s) and does not look for the entry itself: a network's DNS server that remembers "does not exist" would make a look
  that comes too early fail for as long as it remembers. Let's Encrypt decides.
- The redirect is Traefik's `redirectScheme`, not permanent: 302 for GET and HEAD, 307 for the rest (measured). There is no setting for 307 on GET; no
  browser remembers either.

With an own authority a client gets `SSL_CERT_FILE`, which pip gets as `PIP_CERT`; the launcher's container route does not hand that file in, so there
pip loads from the internet and says so. The address has to be a name: pip 25 stops at HTTPS on a number (measured).

Measured with Pebble, Let's Encrypt's test server. Cloudflare was asked with a token that is not valid, so its answers are known and a written entry is not. Not measured: Let's Encrypt itself, a real token, and a renewal.

### What the shared proxy was measured with (si#1408)

With Traefik 3.8.3, `test_carrierproxy_https_e2e.py`; what is marked was seen red without the setting.

- The login's own `Location` stays relative only with `preserveLocationHeader`; Traefik sends the browser to `127.0.0.1` otherwise (seen red).
- `X-Forwarded-*` of a caller is replaced, the names with `_` included. The headers a login sets are taken out by the kernel's own middleware, because
  Traefik does that only where the login is asked (seen red).
- Traefik cleans `..` in a path before it looks for a route and hands `%2F`, `%5C` and `%25` on as they are. So an open path in such a spelling is
  asked for the login (seen red).
- A move from a proxy in the stack to the shared one was open for the time of the deployment, and for good when it ended red (seen red with a front end, a back end and a
  login as containers). So a stricter route holds before the stack is touched.
- A login that sets `Authorization` or `Cookie` still gets the caller's: Traefik takes them out after the question and before the product.
- Compose reads `$` in a value of a stack as a variable; doubled it arrives. **The values of a product's own stack have the same fault**, by the git route
  (measured: `a$b$$c` arrives as `a$c`, `x #y` as `x`). Not changed here.
- A request that takes longer than 60 seconds to arrive is cut off by Traefik's own setting (seen red). An upload of 300 MB arrives.
- HTTP/2 over TLS is on, HTTP/3 is off, and nothing listens on UDP.
- A container on a bridge network reaches the public name on the machine's own address, with its own address as the client.

**Proposed and not built: who hears that a renewal fails.** A task that is red when a certificate of the carrier has fewer than 14 days, run by the nightly
workflow of the repository that declares the carrier; GitHub then sends its mail for a red run. A product that already reads its own certificate can go
on doing so over its public name. The alternative, a service on the carrier that sends messages, needs an address and a login of its own.

## Changed while building

- **An address with a login in it is refused**, and so is one that is none. The message names the variable and never shows the value. Every other
  address is built again from scheme, host, port and path before it is used or shown.
- `password_from` is a key of the block: nothing in the first draft said where the password is read.
- **No upstream gets a login**, Docker Hub included. Everybody in the network reads what the server copies. Nexus has two ways to
  limit that, content selectors and routing rules, and both know a path and a format only: a selector on anything else is refused with
  "expected one of [format, path]" (measured on 3.99.2). A check at the set-up would hold for that day. A Docker Hub token can be limited to
  public repositories, but no documented call says which permission a token has, so simplon could not tell the right one from the
  wrong one. The price is Docker Hub's limit for everybody, 100 pulls in 6 hours for the network's address; a copy that is there does not
  count. What reopens it: that limit reached, or a documented way to read a token's permission.
- Everybody may read from the first run on, not from the second: before the licence nothing is given out anyway, and the
  role is the narrow one.
- No soft limit on the blob store. It only warns inside Nexus, where nobody looks. `status` reads how full the disk is, and is red
  from 80 %.
- PostgreSQL gets `max_connections=200`. Nexus opens up to 100, which is PostgreSQL's own limit, and then the dump before an
  upgrade is refused (measured).
- **PostgreSQL has a password** (scram-sha-256), made at the first set-up, kept as a value of the stack in Portainer and named in the document
  only. Nexus signs in as a role that owns its database and is no superuser; the superuser has no password and gets in through the
  container's own socket only. No port is published. A lost password is said and never replaced. The kernel had no place for a
  generated secret before this one.
- Nexus creates `pg_trgm` itself (measured).
- The calls are made with the curl in Nexus' own image, so no container beside it is needed.
- An upstream whose name does not resolve is refused when the repository is created (measured).
- A list that Nexus has to fetch first can take longer than the 3 seconds of the check (measured). `deploy:carrier` therefore loads
  every file the check asks for once.
- Nexus names itself "using the default encryption key" in its health list. It encrypts the logins of upstreams with it, and there are
  none. Left as it is while that holds.
- What somebody without a login gets (measured on 3.99.2, every GET address of the API without parameters): the declared repositories with their upstream
  addresses, the search in them, whether the server is up, and a list of upload formats. Everything else answers 403.
- Not built, because nothing loads through the server yet: the warning of a build and its repetition at the end of the run (si#1054),
  and the variable in a runner's environment (si#1392).

## The options that were decided on

| # | Question | Options | Recommendation |
|---|---|---|---|
| 1 | Are the licence terms acceptable? | (a) accept; (b) take another server, see "Alternatives" | (a), after reading the five points below |
| 2 | Nexus is unreachable: what does a build do? | (a) say so and use the internet; (b) stop; (c) (a), and a machine can demand (b) | (a) |
| 3 | How are old packages removed? | (a) the public task API; (b) cleanup policies through an internal API, as `support:nexus cleanup` does today; (c) policies made by hand in the web page | (a) |
| 4 | Where does it run? | (a) a machine of its own; (b) a stack on an existing Portainer | (a) |
| 5 | Which repository declares it? | (a) the estate repository; (b) one product; (c) simplon | (a) |
| 6 | HTTP or HTTPS inside the network? | (a) HTTP, for reading public packages only; (b) HTTPS with a certificate every machine trusts | (a) first; (b) before any login is used over the network. Withdrawn, see "Decided" |
| 7 | Does a product declare that it uses Nexus? | (a) no, the machine decides; (b) yes, a switch in each model | (a) |
| 8 | Which database? | (a) PostgreSQL; (b) the built-in H2 | (a) |

The reasons stand in the sections below.

### The licence, for decision 1

This is what the text says [S1], not legal advice. The person who accepts should read these points first:

1. Use is for "internal business purposes". Caching "to provide any third parties with access" is excluded.
2. "Non-public APIs" may not be used. The kernel's `support:nexus cleanup` uses one today (decision 3).
3. The product sends usage data to Sonatype, which may include the IP address. Restricting that is not allowed, and
   Community Edition has no exemption [S2].
4. Access for benchmarking is excluded. si#1392 wants to compare minutes and GB with and without Nexus: whether that is
   meant should be asked before the numbers are published.
5. Sonatype gives no support for this edition.

There are **two** acts for the person, not one: the licence, and since 3.97 an acknowledgement of the telemetry [S2].

## Nexus today

| Question | Answer |
|---|---|
| Versions | 3.99.2 of 2026-12-10. Older lines still get fixes: 3.98.6 is dated 2026-12-11 [S3, S4] |
| Image | `sonatype/nexus3:<version>` (Alpine), `-ubi` as a variant, amd64 and arm64, about 0.5 GB to download [S4] |
| Limits | 40,000 components in total and 100,000 requests a day [S5] |
| Above a limit | nothing new can be added until both are below again; what is stored stays retrievable [S5, S6]. A grace period comes first [S7]; its length for the current limits was not found |
| Licence | every download and upload is refused until an administrator agrees, in the web page or by a POST to `/service/rest/v1/system/eula` that repeats the text [S8]. The acceptance is kept in the instance |
| Telemetry | reports go to `nxrm.telemetry.sonatype.com`. After 30 days with failed reports (10 before 3.98) the server becomes read-only until one succeeds [S2] |
| Database | H2 is built in, "container-based deployments are not supported" with it. PostgreSQL with `pg_trgm` is recommended [S9] |
| Machine | the smallest documented profile is 4 CPUs and 16 GiB for 100 requests a second. Below 4 GB of free disk the database becomes read-only [S9] |
| Upgrade | from 3.71 on H2 or PostgreSQL directly to the latest; the release notes have to be read each time. A backup of the database is mandatory before it; going back is not supported [S10] |
| Backup | database and blobs at the same time; H2 has a task for it, PostgreSQL uses its own tools [S11] |
| Cleanup | the documentation page names only the paid editions for cleanup policies [S12]. Keeping the last N versions needs a paid licence [S13]. Measured: Community Edition 3.99.2 stores such policies |

**Is the limit a problem for us?** The largest npm lock file in the maintainer's repositories names 1,493 packages, and
those repositories had 1,743 workflow runs in the last 14 days, about 125 a day (GitHub API, 2026-12-27; skipped runs
included). If every one of those runs installed that largest file afresh, it would be about 190,000 requests, above the
limit. At a tenth of that it is far below. So the limit is reachable with a fresh machine per job (si#1392), and `status`
has to show the number. How many requests a real job makes, and whether each layer of an image counts, is not known yet.

### What it serves for us

| Format | Upstream | In Nexus | Note |
|---|---|---|---|
| Docker | Docker Hub, ghcr.io | proxy, with an optional login for each upstream [S14] | Docker Hub allows 100 pulls in 6 hours without a login and 200 with a free account [S15] |
| npm | registry.npmjs.org | proxy | |
| PyPI | pypi.org | proxy; pip and uv are named as supported [S16] | |
| Maven | Maven Central, Gradle plugins | proxy | |
| NuGet | nuget.org | proxy, V3 [S17] | |
| apt | a distribution's archive | proxy; without a signing key the upstream's signatures are passed on [S18] | |
| Files | GitHub releases, nodejs.org | raw proxy per host [S19] | |

Proxies for all of these except Gradle plugins and nodejs.org were created on the real server. None could be used for a
download, because that needs the licence.

### Alternatives

| Alternative | What is missing | Reopened by |
|---|---|---|
| Pulp | pull-through for images and npm is a "tech preview"; none was found for PyPI, deb and NuGet [S20] | the licence is refused, and a trial shows our formats work |
| Artifactory OSS, JFrog Container Registry | one has Maven, Gradle and generic files, the other Docker, Helm and generic files; neither has npm, PyPI or NuGet [S21] | JFrog puts them into one free edition |
| `registry` + devpi + verdaccio | three servers, three ways of configuration; one `registry` mirrors one upstream [S22]; Maven and NuGet stay open | a limit of Nexus stops us and images are most of the traffic |
| A caching HTTP proxy | it has to open every HTTPS connection, so every machine and container must trust its certificate | nothing seen; it would be the way for a tool that knows no mirror |

If only one thing is to be cached, `registry` for Docker Hub is the smallest answer: firn measured that nearly all of
the 1.33 GB of an empty machine are images (si#1392).

## What the kernel has already

- `support:nexus` (`adapters/nexusproxy.py`): `up`, `down`, `status`, `repos`, `cleanup`. It starts a compose file **of the
  product** on the **local** docker and runs a script **of the product** to create repositories. One reachable manifest
  declares it.
- `status` is right in its main point: a listing proves nothing, only a real download does. This stays.
- `adapters/carrierproxy.py` (si#1338) is the pattern to follow: a block at the carrier, a kernel-owned compose document,
  a stack with a fixed name, a phase of `deploy:carrier`, and everything through Portainer's API.
- `build:fetch` has checksums, a cache on the machine and `mirrors:`. It refuses `http`.
- `build:image` already writes a `buildkitd.toml` for its builder (si#518).
- Both launchers hand every `DELIVERY_*` variable into the kernel's container.

**Wrong in the kernel today, measured against 3.99.2:**

- `cleanup` says attaching a policy is enough. It is not. Policies only mark; a "compact blob store" task frees the disk
  [S12], and a new server has none. **The disk never shrinks today.**
- `repos` says every creation answers 403 without the licence. All eight creations answered 201.
- `cleanup` writes to `/service/rest/internal/cleanup-policies`. The public API description has no way to write one.

These three are findings of their own and are fixed with step 4 below.

## Measured on the real server

3.99.2 with PostgreSQL 18, 4 GB limit and a 1.5 GB heap, on a busy host. One start. Neither the licence nor the telemetry
was accepted. Container, volumes and image are removed.

| Question | Answer |
|---|---|
| Time until it takes writes | 30 s |
| Memory after a few requests | 1.6 GiB, and 0.26 GiB for PostgreSQL |
| First password | in `/nexus-data/admin.password`; gone once it is changed through the API |
| Anonymous reading | off |
| Works before the licence | password, blob store, repositories, roles, users, realms, tasks, policies |
| Downloads before the licence | 403 with the licence text, for the administrator too |
| **Package lists before the licence** | **npm, PyPI and NuGet answer 200.** The npm package file behind the list is 403 |
| Creating a repository twice | 400, name in use. A PUT of the same content is 204, and it reads back exactly as sent |
| Creating a task twice | 409, name in use |
| Upstream password | never returned; a PUT without it is refused |
| Anonymous role as shipped | reads **every** repository. A role with single repositories works: listed 200, others 401 |
| An upstream with a private address | refused by default |
| Size limit of a blob store | only a warning. The API takes **bytes**; the documentation says MB [S23] |
| Package addresses in npm lists | rewritten to the server's own address |

What clients do when the server is missing or refuses:

| Client | Answer |
|---|---|
| pip, port closed | red after 8 s |
| pip, address silent | red after 98 s |
| BuildKit 0.33.1, mirror answers 404 or 403, or its name is unknown | loads from the original by itself |
| dockerd 29.10.2, mirror answers 404, or its name is unknown | loads from the original by itself |

How images can be redirected:

| Client | Docker Hub | ghcr.io |
|---|---|---|
| BuildKit, `mirrors` with a path | works, asks `/v2/<path>/...` | works |
| dockerd, `registry-mirrors` with a path | works, asks `/<path>/v2/...` | no: the setting covers Docker Hub only, and a `hosts.toml` under `/etc/containerd/certs.d` was ignored |

Nexus documents both forms: `/v2/<repository>/...` (path-based routing) and `/repository/<repository>/v2/...` [S14]. So no
extra port per repository is needed. That Nexus answers these two clients correctly is **not** measured.

## What a person writes and types

In the estate repository, once:

```
carriers s_carriers typeOf Carriers {
  entry packages typeOf Carrier {
    proxmox ... { }                  // as today: node, template, storage, cores, memory, disk
    portainer ... { url_from = "PACKAGES_PORTAINER" }
    nexus server typeOf CarrierNexus {
      host = "packages.example.org"  // required: the public name
      port = 443                     // required
      keep_days = 30                 // required: how long an unused package stays
      password_from = "PACKAGES_NEXUS"
      dns_provider = "cloudflare"
      dns_variables = "CF_DNS_API_TOKEN"
    }
  }
}
```

`CarrierNexus` is new in the M2 (`manifest.firn`), beside `CarrierProxy`. The repositories are the kernel's (next
section). An additional one is an entry with a name, a format and an upstream.

Then:

1. `./estate.sh network deploy carrier`: makes the machine, Portainer and Nexus, and sets up everything that works
   without the licence. It ends red, "waits for a person", with the address, the two texts to accept and the next step.
2. The person opens the web page, signs in and accepts, or does not.
3. The same command again: opens anonymous reading, downloads one small file per format and is green. A third run changes
   nothing and says so.
4. On each machine that shall use it: `DELIVERY_NEXUS_URL=https://<name>`.
5. `./<product>.sh build all` on such a machine loads through Nexus what decision 6 allows.

In step 1 the machine exists although the run is red. The message has to say which phases are done.

## Where it runs (decision 4)

A machine of its own. Nexus never stops writing by itself: its size limit only warns (measured). On a shared disk it
would take the space of every other stack. On its own disk the worst case is a Nexus that becomes read-only below 4 GB,
and builds go on through the internet.

The block works on any carrier with a Portainer, so option (b) costs nothing extra. `deploy:carrier` then warns that the
disk is shared.

The compose document is the kernel's: Nexus and PostgreSQL pinned by digest, 120 s to stop, a health check, volumes with
fixed names. PostgreSQL has no port outside the stack. A machine with 4 CPUs, 6 GB and 200 GB is a reasonable start;
these are values of the estate, not defaults.

Only `deploy:carrier` of the declaring repository touches the server. A product's `deploy:up` never does, or products
with different kernel versions would replace each other's server (the same rule as si#1338).

## Repositories: created and changed without clicking

Fixed names, because every consumer derives its address from them:

`docker-hub`, `ghcr`, `npm`, `pypi`, `maven-central`, `gradle-plugins`, `nuget`, `files-github`, `files-nodejs`

apt is left out at first: it would need a change in every Dockerfile. Reopened by the first measured job in which apt
packages are a large part.

For each thing the kernel reads what is there, compares it, and writes only a difference: blob store, realms, roles,
repositories, tasks. The answer per item is "created", "changed", "as declared" or "failed". Special cases:

- **A repository nobody declares** is named, not deleted. The seven that Nexus ships are deleted on the first setup only.
- **Versions do not change under a name**, so files are kept without asking upstream again; lists are refreshed daily. "Not
  found" is remembered for 5 minutes and not for a day, because an upstream under rate limiting answers wrongly.

## Who may do what

| Who | May | Signs in |
|---|---|---|
| Everyone in the network | read the listed public repositories | no |
| Kernel, from the declaring repository | everything | administrator password from `<PREFIX>_PASSWORD`, sent only inside the server's machine |
| Nexus towards Docker Hub | pull | none, see "Changed while building" |

- The administrator password does not cross the network in clear text: the call is made from a container beside Nexus,
  through Portainer's HTTPS API. `support:nexus` already works this way with the local docker.
- Anonymous reading gets a role that lists the repositories one by one, never the shipped one.
- **Private packages do not go through Nexus.** A repository with an upstream login shows everything that login can see to
  everyone who may read it. A private ghcr.io image is loaded directly, with the job's own token. An account for Docker
  Hub must therefore be one without private images; the kernel cannot check that and says it.
- Nobody writes packages. The first repository of our own needs a login per writer, HTTPS (decision 6) and a backup.

**HTTP (decision 6).** See "What may come over HTTP" and "HTTPS from the start" above.

## How products and CI find it (decision 7)

`DELIVERY_NEXUS_URL` on the machine. Not set: everything as today, nothing is said, because nothing was promised.

- The address never stands in a product's repository, an image, a lock file or a workflow.
- A GitHub-hosted runner cannot reach the network, has no variable and works as today.
- `deploy:carrier` with `runner:` writes it into the runner's environment, and si#1392 into each fresh machine.
- For dockerd the same step writes `registry-mirrors`, with HTTPS only. On a developer's machine that is a
  person's step; the kernel does not change a daemon it did not set up.

A switch per product (option b) would be a line in every product that changes nothing on a machine without the variable.

| Tool | How it gets the address |
|---|---|
| pip | `PIP_INDEX_URL` |
| npm | `NPM_CONFIG_REGISTRY` |
| Maven, Gradle | a generated settings file and init script, mounted read-only |
| NuGet | a generated `nuget.config` |
| BuildKit | `mirrors` in the builder's `buildkitd.toml` |
| `build:fetch` | asks Nexus after its own cache and before `url:`; the sha256 decides. An entry with `token_from:` never asks |

Over plain HTTP each only as "What may come over HTTP" says. An explicit setting by the person (`PIP_INDEX_URL` already set) wins.

**Three traps, each with a rule:**

- *Lock files.* A lock file written through Nexus can carry its address (npm lists are rewritten, measured). `npm ci` turns
  only `registry.npmjs.org` into the configured registry [S24]. Rule: when a run through Nexus leaves its address in a tracked
  file, the run is red and names the file. How uv reacts to another index with a locked file has to be measured first.
- *Images.* A build argument stays visible in an image's history. Rule: inside a build, addresses are handed over as a
  secret mount (si#1360), never as an argument.
- *Other bytes.* A file from Nexus with another sha256 is red, as for `mirrors:` today. It is not an outage.

## When Nexus is unreachable (decision 2)

The kernel asks once per run, before the first tool, with a limit of 3 seconds, from where the tool will run (host or
container). It asks for **one small file**, not for a list: without the licence the lists answer 200 and the files 403, so
a check of the list, or "any answer counts", would send pip into a red run.

| Option | For | Against |
|---|---|---|
| (a) one warning, then the internet | a cache never stops a build; netctl does this today; BuildKit and dockerd do it by themselves (measured), so (b) would not even hold for images | rate limits come back unseen if nobody reads the warning |
| (b) red, naming the address (si#673) | nobody works past a broken server | one server stops every product, also for a cache nobody needed |
| (c) (a), and `DELIVERY_NEXUS_REQUIRED=1` on a machine means (b) | useful for si#1392 to prove that nothing loads around Nexus | one more switch, and it does not hold for images |

Recommended: (a). The warning says which of three cases it is: no answer, licence not accepted, or file not served. The
end of the run repeats it. (c) is reopened when a fresh machine is found loading from the internet unnoticed.

**One file does not prove the rest.** A server above its limits, without telemetry for 30 days or with a full disk still gives the file it
has. So when pip fails with the server's address, the server is named and pip runs once more without it. Each client of si#1054 needs an answer to the
same question, and a second run is only right for a line that installs: a red test run would simply run twice.

## Growth and cleanup (decision 3)

- **Unused packages:** one task per repository, "delete unused components", with `keep_days`. It is in the public task list,
  works on "not requested for N days" and is made for proxies. Sonatype calls it replaced by cleanup policies [S25], so it may
  disappear in a later version; the test below would show that before an upgrade.
- **Freeing the disk:** one compact task per blob store, daily, after the cleanup. Without it nothing gets smaller.
- **Images:** layers without a tag are removed by a task of their own, which also takes images loaded by digest [S12]. The
  kernel pins by digest. For a cache that costs one more download; for images of our own it would be a loss.
- **Warnings:** a soft limit at 80 % of the disk. `status` shows disk, components and requests of the last day, each against
  its limit, and is red above it. A number that cannot be read is "not known", never 0.
- **When full:** a shorter `keep_days` and a run of the tasks, or a bigger disk. Nexus cannot delete "the oldest until it
  fits".

## Upgrade and backup

- The version is pinned in the kernel. A new kernel in the estate repository and `deploy carrier` move it. Nothing moves
  by itself.
- Before the version changes, Nexus stops and the kernel writes a dump of the database beside it. If that fails, nothing is
  changed. One dump is kept.
- An older version than the one running is refused.
- **No regular backup.** Everything in it is declared in the model or can be downloaded again. After a loss: `deploy
  carrier`, and the person accepts the licence again. Reopened by the first repository of our own.

## The test with the real image

An e2e file, run when the Nexus code or its pin changes. No test accepts the licence, so it ends where this
measurement ended:

1. The stack comes up and takes writes within a limit.
2. Setup creates everything. A second run reports "as declared" for every item and sends no write except passwords.
3. One repository is changed by hand: the next run names and repairs exactly that one.
4. Anonymous reading reaches a listed repository and not an unlisted one.
5. The check says "licence not accepted" and not "reachable", though the npm list answers 200.
6. After a restart everything is still there.
7. The code contains no call that writes to the licence or telemetry address (a census in the unit tests).

With the licence, by hand on the maintainer's server, once and after each upgrade, recorded in si#1393: load an image, a
Maven, an npm and a PyPI package from another machine; cut the internet; load them again; let the cleanup run with a
short time and see the disk get smaller. Cutting the internet for days makes the server read-only (telemetry), so it is
cut for the test only.

## Steps

| # | Step | Verified by |
|---|---|---|
| 1 | M2 and reader for `CarrierNexus`; refusals for a missing `keep_days` or `port`, a carrier without Portainer | unit tests seen red; the refusal census |
| 2 | Compose document, stack `simplon-nexus`, phase of `deploy:carrier` | e2e 1 and 6 |
| 3 | Setup by comparison: password, roles, repositories; the stop for the person | e2e 2, 3, 4, 7 |
| 4 | Cleanup and compact tasks; `status` with limits; the three wrong statements above removed | e2e 2; the disk on the real server |
| 5 | `DELIVERY_NEXUS_URL`, the check, the fixed names, in one module every consumer uses | unit tests for the three cases; e2e 5 |
| 6 | Deployed in the network; the person accepts | the list "with the licence" |
| 7 | `build:fetch` and the builder's mirrors | the first run fills Nexus, a second machine loads from it |
| 8 | Old `nexus:` section retired, once netctl uses the shared server | netctl's branch is green without it |

Steps 1 to 5 need no server. Step 6 needs decisions 1, 4, 5 and 6.

## The other tickets of M4.3

Order: **si#1393 steps 1 to 5**, beside it one change of the launchers for **si#1399 (part), si#974 and si#1053**, then
**si#1054**, then **si#672**. Each launcher change makes every product render its launchers again, so the three go
into one release.

**si#1399, actions and `get-pip.py` pinned. First, needs nothing from Nexus.** The text is right about the actions: those in
`workflowgen` and `releasepipeline` are named by tag or branch, three are pinned by commit. Half the `get-pip.py` part
exists: `adapters/pyvenv.py` pins address and sha256 since si#668, only the shell launcher still pipes the moving address
into Python. Render the same constants there. Images: the emulation image and most images the kernel starts are pinned
by tag, only a few by digest. The check for newer versions is a command that proposes, not a gate.

**si#974, the `.cmd` launcher rewrites itself. Second, needs nothing from Nexus.** Still true in the template: three
places end with a separate `exit /b %ERRORLEVEL%` line. It cannot be measured on Linux. A GitHub-hosted Windows runner is a
real Windows host and the kernel already runs jobs there, so most points can be measured without a machine of our own;
the Python of the Microsoft Store probably not. Measure first, then change.

**si#1053, additions to the launcher. Third, needs step 5: the variable, the check and the name `pypi`, not a running
server.** The extension point asked for is no longer needed for the package index: both launchers read
`DELIVERY_NEXUS_URL` before the first pip. What remains is a list of further source directories for `PYTHONPATH`, on both
routes. Outdated in the text: the index "from the `nexus:` section", and netctl's check, which accepts any HTTP answer. That
check would choose a server without a licence, and pip would be red. The check runs with the `python3` this route has
anyway, so it needs no curl.

**si#1054, tools through Nexus. Built** (`tasks/packageserver.py`), except the `mirrors` of part 5. A download through the real server waits for its licence; the tools were measured against a stand-in. Outdated in the text: the
`nexus:` section as the source, and its contradiction with si#673, which is decision 2. The parts, each a commit of its own:

1. `toolchain:run` hands over the address: npm (one variable), Maven (a settings file), Gradle (an init script, for the plugins too) and NuGet (a config file),
   mounted read-only. With `network: none` nothing. The question is asked from a container, not from the kernel.
2. Behind each the check of "What may come over HTTP", so a reader for `package-lock.json`, `verification-metadata.xml` and `packages.lock.json`.
3. What happens when the server gives its one file and then not the rest. **To decide:** a second run without the server is right for `npm ci` and wrong for a line that
   also runs tests. Proposal: only the `prepare:` line of si#672 runs again, and every other line is red and names the server.
4. Red when the server's address is in a tracked file afterwards (a lock file).
5. `build:image`: `mirrors` in the builder's `buildkitd.toml` and in the comparison that decides whether the builder is made again, and the address as a secret mount.
6. The end of the run repeats what was loaded around the server.

Parts 1 to 4 are about 900 lines with their tests, 5 and 6 about 400. Parts 1, 3 and 5 are done only when a real download went through, which needs the licence.

**si#672, parameters of `toolchain:run`. Built** (`tasks/uptodate.py`): `inputs:`, `prepare:`, `tools:`, a declared output that is not there is red in every run,
and an image with only a `local:` name that is not built is refused with the command that builds it. By content and not by date as the ticket says: a
fresh checkout has new dates everywhere, and a date does not show a deleted input. Struck: "image and network once per toolchain", which is si#345 (M5.2), and the
`prepare:` of derived jobs from the comment of 2026-12-27, which is about `ci:` and should be a ticket of its own.

**si#1392 (M4.4)** gets from here: the variable and the docker settings for a fresh machine, and the numbers of `status`.
Nexus does not bring back built image layers; that needs a registry cache for buildx, which would be the first
repository somebody writes to.

## Not known

- Everything behind the licence: real downloads per format, the bearer login of an anonymous docker client, the cleanup
  and compact tasks on real content, behaviour above the limits.
- Whether "delete unused components" works in Community Edition. It is offered; it was not run.
- Whether PostgreSQL's `pg_trgm` is created by Nexus itself. It was created by hand before the start.
- npm, Maven, Gradle, NuGet and uv against a missing server. Only pip, BuildKit and dockerd were measured.
- Whether a runner's private network path to the server holds inside an unprivileged LXC. It needs the real carrier.

## Sources (read 2026-12-27)

- S1 Community Edition licence: https://www.sonatype.com/dnt/usage/community-edition-eula
- S2 Telemetry: https://help.sonatype.com/en/nexus-repository-telemetry.html
- S3 Release notes 3.99: https://help.sonatype.com/en/sonatype-nexus-repository-3-99-0-release-notes.html
- S4 Image tags: https://hub.docker.com/r/sonatype/nexus3/tags and https://github.com/sonatype/docker-nexus3
- S5 Usage Center: https://help.sonatype.com/en/usage-center.html
- S6 "How to restore usage" (search excerpt only): https://www.sonatype.com/hubfs/How-to-restore-Nexus-Repository-usage.pdf
- S7 Forum answer on the limits: https://community.sonatype.com/t/inquiry-regarding-the-applicability-of-usage-limits/16048
- S8 Licence API: https://help.sonatype.com/en/eula-rest-api.html
- S9 System requirements: https://help.sonatype.com/en/sonatype-nexus-repository-system-requirements.html
- S10 Upgrade: https://help.sonatype.com/en/upgrade-nexus-repository.html and
  https://help.sonatype.com/en/nexus-repository-upgrade-paths.html
- S11 Backup: https://help.sonatype.com/en/prepare-a-backup.html and
  https://help.sonatype.com/en/configure-and-run-the-backup-task.html
- S12 Cleanup: https://help.sonatype.com/en/cleanup-policies.html
- S13 Release notes 3.95: https://help.sonatype.com/en/sonatype-nexus-repository-3-95-0-release-notes.html
- S14 Docker: https://help.sonatype.com/en/docker-registry.html,
  https://help.sonatype.com/en/proxy-repository-for-docker.html and
  https://help.sonatype.com/en/docker-repository-reverse-proxy-strategies.html
- S15 Docker Hub limits: https://docs.docker.com/docker-hub/usage/pulls/
- S16 PyPI: https://help.sonatype.com/en/pypi-repositories.html
- S17 NuGet: https://help.sonatype.com/en/nuget-repositories.html
- S18 apt: https://help.sonatype.com/en/apt-repositories.html
- S19 Raw: https://help.sonatype.com/en/raw-repositories.html
- S20 Pulp (search excerpts only, the site refused the read): https://pulpproject.org/pulp_container/docs/admin/guides/pull-through-caching/
  and https://pulpproject.org/pulp_npm/docs/user/guides/pull-through_cache/
- S21 JFrog (search excerpts only): https://docs.jfrog.com/installation/docs/feature-comparison-matrix-for-self-mangaged-jpds
- S22 Registry mirror: https://distribution.github.io/distribution/recipes/mirror/
- S23 Blob stores: https://help.sonatype.com/en/blob-stores.html
- S24 npm configuration, `replace-registry-host`: https://docs.npmjs.com/cli/v11/using-npm/config
- S25 Tasks: https://help.sonatype.com/en/tasks.html
