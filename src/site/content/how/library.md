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

```yaml
artifacts:
  shop-library: { kind: directory, registry: ghcr.io/example, repository: shop-library, path: build/library }
  library-check: { kind: test-result, path: build/test/library.json }
ci:
  build:
    commands:
      library:
        task: "build:library"
        produces: { library: shop-library }
        with:
          environments: [prod]
          describe:
            - SHOP_NAME the name customers type into the browser
            - SHOP_PASSWORD the password of the database
  test:
    commands:
      library:
        task: "test:directory"
        consumes: { directory: shop-library }
        produces: { test-result: library-check }
  release:
    commands:
      library: { task: "release:library", consumes: { directory: shop-library, evidence: [library-check] } }
cd:
  environments:
    prod:
      backend: portainer
      carrier: box
      stack: shop
      compose: deploy/compose.yml     # sent by the kernel, no repository for Portainer to clone
      required: [SHOP_NAME, SHOP_PASSWORD]
      secret: [SHOP_PASSWORD]
```

Take the three commands into the release aggregate, the last one after the image is published: `deploy up` of an estate
deploys the image that carries the library's own version.

| `build:library` takes | |
|---|---|
| `environments` | the ones an estate may deploy; each on the backend `portainer` or `docker` |
| `describe` | `NAME the sentence` for each name in `required:` and `optional:` |
| `commands` | the product's own commands, as they are typed: `deploy backup`. Their Python package is packed too |
| `files` | files or folders those commands read |

A command of the product's own finds its files below `context.current().root`, which is read-only here, and writes below
`context.current().work`. In a checkout the two are the same directory. A value it reads stands under its `env: pass:`.

**`build:library` refuses**, with the way out in the message:

- a `requirements.txt` without an exact `simplon==<version>`: a library runs with the simplon it was tested with, in
  the kernel image of that version. With commands of the product's own, every other line has to be exact too;
- an environment with `proxy:`, whose host is an address of one estate, or with a `repository:` and no `compose:`;
- a variable the compose file reads that is in neither `required:` nor `optional:`. With a default in the file it would
  be used without a word, and without one the deployment would fail;
- a compose file that takes something from beside it: `build:`, `env_file:`, `extends:`, `include:`, a relative volume,
  a config or secret with `file:`. Only the document is sent;
- a value without a sentence.

An `optional:` value may have a default in the compose file. When an estate leaves it out, `deploy up` says so.

What stays with the checkout: a lab, dev servers, `deploy carrier`, and everything under `ci:`.

## In the estate's repository

Once, to write the two files:

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/here" ghcr.io/marcozwyssig/simplon:v0.93.0 \
  python -m simplon.cli.bootstrap init shop --estate ghcr.io/example/shop-library --dir /here
```

Then, with `docker login ghcr.io` done when the package is private:

```bash
./shop.sh use v1.4.0            # looks the version up and writes it into estate.yaml with its digest
./shop.sh estate example        # prints the values to fill in
```

```yaml
library: ghcr.io/example/shop-library:v1.4.0@sha256:<digest>
estates:
  home:
    values:
      BOX_URL: https://portainer.example.org
      SHOP_NAME: shop.example.org
    file: home/devices.yaml     # only for a product that reads an estate file of its own
```

```bash
export BOX_TOKEN=... SHOP_PASSWORD=...
./shop.sh prod deploy --estate home up
./shop.sh prod monitor --estate home status
```

A value is taken as it is written: `0755` stays `0755`, and `no` stays `no`.

**Changing the version** is `./shop.sh use v1.5.0`, a look at the diff, a commit and `up`. Another version stays in the
cache of the machine, so going back is the same command.

| refused | |
|---|---|
| a required value is missing | every missing one is named, those of the file and those of the environment |
| a secret stands in `estate.yaml` | with its line, and never with its value |
| a name in `values:` that nothing in the library reads | so that a typo is not ignored |
| `up --version` with another version than the library's | `use` changes it, since the deployment can differ too |
| the version beside the digest is another one | |
| the registry does not have the version, or wants a login | |
| the registry does not answer, and the version is not on this machine | |

**What the machine needs:** docker, and curl for the first start, which downloads the pinned `oras`. The first start of
a version also pulls its kernel image and, for commands of the product's own, installs their packages from PyPI. Later
starts fetch nothing. The launcher is a bash script,
without a counterpart for Windows yet, and was run on Linux only so far.

**Where things lie:** the library in `~/.cache/simplon/libraries`, mounted read-only. What a command writes, its record
of output included, goes to `.simplon/` beside the launcher, which git ignores.

**The record of a deployment names the library**, version and digest, and `monitor status` prints it.
