---
title: "Deploying without the repository"
weight: 9
---

A product's deployment as a published library (si#1149). Whoever runs an installation, an **estate**, needs neither the
product's repository nor a build: a directory with two files, and docker.

The example product is `shop`, its estate `home`.

## What each side keeps

| the library, published by the product | the estate's own repository |
|---|---|
| the commands under `cd: deploy:` and `cd: monitor:` | `shop.sh`, the launcher, the same for every version |
| the compose files | `estate.yaml`: the version, and the values of each estate |
| the names of the values, with a sentence for each | |

**No value of an estate comes out of the library, not as a default either.** A missing one ends the command before
anything starts, and the message names all that are missing. Secrets stand in neither: they are read from the
environment of the command.

## In the product's manifest

A whole one, for a product with one image. The parts a library needs are the artifact `shop-library`, the three commands
for it, and the `compose:` of the environment.

```yaml
product: shop
words: 2
deploy: { kind: server, source: { artifacts: app } }
artifacts:
  app: { kind: image, registry: ghcr.io/example, repository: shop, dockerfile: Dockerfile, context: . }
  app-check: { kind: test-result, path: build/test/app.json }
  shop-library: { kind: directory, registry: ghcr.io/example, repository: shop-library, path: build/library }
  library-check: { kind: test-result, path: build/test/library.json }
  notes: { kind: release-notes, path: build/notes.md }
  tag: { kind: tag }
  gh: { kind: github-release }
  all: { kind: release }
carriers:
  box: { portainer: { url_from: BOX } }     # BOX_URL, BOX_TOKEN
ci:
  build:
    tasks:
      image: { command: "build:image", produces: { image: app } }
      library:
        command: "build:library"
        produces: { library: shop-library }
        with:
          environments: [prod]
          describe:
            - SHOP_NAME the name customers type into the browser
            - SHOP_DATA the folder on the host that holds the orders
            - SHOP_PASSWORD the password of the database
  test:
    tasks:
      image: { command: "test:image", level: component, consumes: { image: app }, produces: { test-result: app-check } }
      library:
        command: "test:directory"
        level: component
        consumes: { directory: shop-library }
        produces: { test-result: library-check }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: notes } }
      image-push: { command: "release:image", consumes: { image: app, evidence: [app-check] } }
      library-push: { command: "release:library", consumes: { directory: shop-library, evidence: [library-check] } }
      tag: { command: "release:tag", consumes: { release-notes: notes }, produces: { tag: tag } }
      gh-publish: { command: "release:github-publish", produces: { github-release: gh } }
      all:
        depends_on: [check, notes, build image, test image, build library, test library, image-push, library-push, tag,
                     gh-publish]
        passes: [tag]
        stop_on_failure: true
        produces: { release: all }
        help: "The release."
cd:
  default: prod
  environments:
    prod:
      backend: portainer
      carrier: box
      stack: shop
      compose: deploy/compose.yml     # sent by the kernel, no repository for Portainer to clone
      required: [SHOP_NAME, SHOP_DATA, SHOP_PASSWORD]
      secret: [SHOP_PASSWORD]
  deploy: { tasks: { up: { command: "deploy:up" }, down: { command: "deploy:down" } } }
  monitor: { tasks: { status: { command: "monitor:status" } } }
```

And its `deploy/compose.yml`:

```yaml
services:
  app:
    image: "ghcr.io/example/shop:${SIMPLON_VERSION:?}"
    ports: ["127.0.0.1:8080:8080"]
    volumes: ["${SHOP_DATA:?}:/data"]
    environment: { NAME: "${SHOP_NAME:?}", PASSWORD: "${SHOP_PASSWORD:?}" }
```

`library-push` stands after `image-push`, because an estate deploys the image that carries the library's own version.
The other order is refused, and so is a push while the registry does not have that image.

| `build:library` takes | |
|---|---|
| `environments` | the ones an estate may deploy; each on the backend `portainer` or `docker` |
| `describe` | `NAME the sentence` for each value: `required:`, `optional:`, and `env: pass:` of the packed commands |
| `commands` | the product's own commands, as they are typed: `deploy backup`. The modules they import are packed too |
| `files` | files or folders those commands read |
| `secret` | which of the `env: pass:` names that no environment declares are secret; the others go into `estate.yaml` |

A command of the product's own finds its files below `context.current().root`, which is read-only here, and writes below
`context.current().work`. In a checkout the two are the same directory. A value it reads stands under its `env: pass:`,
and is asked for like any other, unless an environment has it under `optional:`.

**What is packed** is what git tracks, and of the code only the modules the commands import, in every package of the
product. The build prints each file, and which names an estate writes into its file and which it sets as a secret. It
starts the packed library once, which finds what is missing at the start and nothing later.

**A module loaded by its name is not packed**, and neither is a file no `files:` names. The build warns with file and line
where packed code has `import_module`, `__import__` or `__file__`: import the module plainly, and name the file under
`files:`. A file below a packed package lies below it at the estate too, so `Path(__file__).parent / "sql/x.sql"` works.
Other ways to load something, `importlib.resources` or `exec`, are not reported.

**`build:library` refuses**, with the way out in the message:

- a `requirements.txt` without an exact `simplon==<version>`: a library runs with the simplon it was tested with, in
  the kernel image of that version. With commands of the product's own, every other line has to be exact too;
- an environment with `proxy:`, whose host is an address of one estate, or with a `repository:` and no `compose:`;
- a host address in `ports:`, a path on the host in `volumes:`, and one in `directories:`. Those are places of one
  estate: read them from a variable, `${SHOP_DATA:?}`;
- a variable the compose file reads that is in neither `required:` nor `optional:`. With a default in the file it would
  be used without a word, and without one the deployment would fail;
- a compose file that takes something from beside it: `build:`, `env_file:`, `extends:`, `include:`, a relative volume,
  a config or secret with `file:`. Only the document is sent;
- a value without a sentence, and a file git does not track.

An `optional:` value may have a default in the compose file. When an estate leaves it out, `deploy up` says so.

What stays with the checkout: a lab, dev servers, `deploy carrier`, and everything under `ci:`.

## In the estate's repository

Once, to write the two files:

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/here" ghcr.io/marcozwyssig/simplon:v0.94.0 \
  python -m simplon.cli.bootstrap init shop --estate ghcr.io/example/shop-library --dir /here
```

Then, with `docker login ghcr.io` done when the package is private:

```bash
./shop.sh use v1.4.0            # looks the version up and writes it into estate.yaml with its digest
./shop.sh estate example        # prints the `estates:` to put below the `library:` line
```

```yaml
library: ghcr.io/example/shop-library:v1.4.0@sha256:<digest>
estates:
  home:
    values:
      BOX_URL: https://portainer.example.org
      BOX_ENDPOINT: 1          # the number of the Docker environment, as Portainer shows it in its address
      SHOP_NAME: shop.example.org
      SHOP_DATA: /srv/shop
    file: home/devices.yaml     # only for a product that reads an estate file of its own
```

```bash
export BOX_TOKEN=... SHOP_PASSWORD=...
./shop.sh prod deploy --estate home up
./shop.sh prod monitor --estate home status
```

A value is taken as it is written: `0755` stays `0755`, `no` stays `no`, and `a$b` arrives as `a$b`. For an environment on Portainer, one that starts with a
quote, or has a line break or a ` #` in it, would not arrive as it is, so `up` refuses it by name. Blanks at either end are
cut off, as from every value the kernel reads.

| of Portainer, beside `BOX_URL` and `BOX_TOKEN` | |
|---|---|
| `BOX_ENDPOINT` | required, since a wrong one is another docker host |
| `BOX_INSECURE` | `true` for a Portainer whose certificate nobody signed; left out, the certificate is checked |
| `BOX_GHCR_USER`, `BOX_GHCR_PASSWORD` | for private images on ghcr.io: the GitHub account, in the file, and a token with `read:packages`, in the environment. Portainer keeps them |

**Two estates on one Portainer** need two names for their stacks, and the name comes from the library: the product
declares an environment for each. `up`, `down`, `stop`, `start` and a command in the stack leave a stack alone that is
recorded for another estate or environment, and a Portainer stack simplon did not deploy. After a rename, take the former
name back or remove the stack once. With `backend: docker`, a container that carries no record is named and then removed
by `down`, also one simplon never started.

**Changing the version** is `./shop.sh use v1.5.0`, a look at the diff, a commit and `up`. Another version stays in the
cache of the machine, so going back is the same command.

| refused | |
|---|---|
| a required value is missing | every missing one is named, those of the file and those of the environment |
| a secret stands in `estate.yaml`, or an address with a login in it | in any estate of the file, with its line, and never with its value |
| a name in `values:` that nothing in the library reads | in any estate of the file, so that a typo is not ignored |
| `up --version` with another version than the library's | `use` changes it, since the deployment can differ too |
| the version beside the digest is another one | |
| the registry does not have the version, or wants a login | |
| the registry does not answer, and the version is not on this machine | |

**What the machine needs:** docker, and curl for the first start, which downloads the pinned `oras`. The first start of
a version also pulls its kernel image and, for commands of the product's own, installs their packages from PyPI. Later
starts fetch nothing. `DELIVERY_NEXUS_URL` has no effect here: this launcher does not read it, and those packages come from PyPI. The launcher is a bash script,
without a counterpart for Windows yet, and was run on Linux only so far.

**Where things lie:** the library in `~/.cache/simplon/libraries`, mounted read-only. What a command writes, its record
of output included, goes to `.simplon/` beside the launcher, which git ignores.

**The record of a deployment names the library**, version and digest, and `monitor status` prints it.

## What is not pinned

- **Packages below the ones in `requirements.txt`.** The wheel asks for exactly the lines that stand there; what those
  need themselves pip chooses on the day a machine installs the library. Write a complete list, as `pip freeze` prints
  it, when that matters.
- **The kernel image**, which is taken by its tag. The launcher compares the simplon version in it.
- **The tag of a published version.** A release that is run again pushes it again: the same files give the same digest,
  and changed ones move the tag. An estate is not moved by that, since its file names the digest.

## A stack Portainer cloned until now

Exchange `repository:` for `compose:` and run `deploy up`; no `deploy down` is needed. Measured with Portainer 2.27.0,
2.33.0 and 2.45.0:

| | `deploy up` over it | `deploy down`, then `deploy up` |
|---|---|---|
| the stack | is the same one, and no longer names the repository | is a new one |
| named volumes | stay, and the new containers have them | stay, and the new containers have them |
| anonymous volumes | stay on the host, and the new containers get new, empty ones | the same |
| folders on the host | are not touched | are not touched |

**Data in an anonymous volume** (`- /data` without a name, or a `VOLUME` of the image that the compose file does not
name) is therefore out of reach of the new containers. That is so with every deployment through Portainer, from a
repository too. Give such a volume a name, and copy what is in it, before the next `deploy up`.
