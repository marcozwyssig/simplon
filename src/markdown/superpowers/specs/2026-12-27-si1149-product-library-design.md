# A product's commands as a published library, run without a checkout (si#1149)

Status: approved by Marco on 2026-12-27 with every proposal, and built; "As built" names the differences.
The example product is called `shop`, its estate `home`. Sizes marked "about" are
estimates; everything under "Measured" was run.

## Decided by Marco

- The commands are exported as a Python library (a wheel). It lies in ghcr beside the product's images and is moved with
  `oras`. An image holding kernel and product, and a Python package index, are rejected.
- The library holds the commands, the manifest, the templates and a description of the values an estate must give.
- No value of an estate comes from the library, not even as a default. A missing one stops the command before anything
  starts, and the message names it. An example file may be in the library and is never loaded.
- The pinned version is the one that runs. An unknown one is refused. The library names the simplon version it was
  tested with, and the launcher uses that one.
- What a command writes never lands in the installed library.

## What a user types

Once per machine: `docker login ghcr.io`. Then, in the estate's repository:

```bash
./shop.sh prod deploy --estate home up
./shop.sh prod deploy --estate home version
./shop.sh use v1.5.0          # writes the new pin; the user reads the diff and commits
```

The product's repository, a build and a Python on the machine are not needed. Docker is.

## What stands in the estate's repository

| File | Written by | Holds |
|---|---|---|
| `shop.sh`, `shop.cmd` | simplon | the launcher; the same for every version |
| `estate.yaml` | the user | the pin and the estate's values |

```yaml
library: ghcr.io/example/shop-commands:v1.4.0@sha256:<digest>
estates:
  home:
    carrier: { portainer: { url: https://portainer.example.org } }
    values:
      SHOP_NAME: shop.example.org
      SHOP_DATA_DIR: /srv/shop
    file: home/devices.yaml     # optional: the product's own estate file, handed on unread
```

The digest stands beside the version because a tag in a registry can be moved. `use` looks it up.

Secrets do not stand in this file. They come from the environment of the call, as `required:` and `secret:` read them
today.

## What stands in the library

One wheel, tagged with the product's version:

- the manifest as YAML. A product that models it in firn packs the rendered text, so no firn starts at the estate;
- the Python code of the product's own commands, if it has any;
- the templates and the compose file of the deployment;
- the values an estate must give. This is the existing `required:`, `optional:` and `secret:` of an environment, plus
  one line of explanation per name. `./shop.sh estate example` prints a file to fill in; nothing reads it back;
- the exact simplon version, as the wheel's own requirement (`simplon==X.Y.Z`).

Only `deploy` and `monitor` are offered from a library. `build`, `test` and `release` need the source, so they are
absent from the help and an attempt says why.

## The parts

| Part | Who | Size |
|---|---|---|
| `build:library` packs the wheel, `release:library` pushes it with `adapters/githubpackages.push` | kernel | about 350 lines |
| The estate launcher, two templates: read the pin, fetch once, start the kernel image the library names | kernel | about 280 lines |
| A second directory in `ProductContext`: `root` is read, `work` is written; in a checkout both are the same | kernel | about 10 files, 60 lines |
| `estate.yaml`: reader, checks, `estate example`, `use` | kernel | about 300 lines |
| The Portainer backend sends the library's compose file instead of naming a repository to clone | kernel | about 120 lines |
| `simplon init --estate` writes the files above | kernel | about 100 lines |
| Declaring the library in the manifest, moving the deployment's definition into it | product | manifest only, when the product deploys through a kernel backend |
| Code that finds its files or writes below the root | product | only for commands of its own; each has to name `root` or `work` |

`context.root` is used in 281 lines of the kernel. Only the ones `deploy:*` and `monitor:*` reach have to choose:
`tasks/deploy`, `monitor`, `carrier`, `composestack`, `adapters/portainer`, `estates`, `tools`, and `cli`.
The dev servers and the rest stay with a checkout.

## How a start runs

1. The launcher reads `library:` from `estate.yaml`. If that digest is in the user's cache, step 2 is skipped.
2. It fetches the wheel with the pinned `oras`, which it downloads once and checks against its checksum. `oras` reads the
   login `docker login` stored, including a credential helper. The wheel is unpacked beside its final place and moved
   there only when complete.
3. It starts the kernel image of the version the library names. The library and the estate's repository are mounted
   read-only, `.simplon/` in the estate's repository is the writable work directory.
4. The kernel checks `estate.yaml` against the library's description and names everything that is missing at once.
5. The command runs.

Offline: a version fetched before starts without any network, as long as its kernel image is there too. The command
itself still needs what it talks to.

## The refusals

| Refusal | Kind |
|---|---|
| The pin names a version or digest the registry does not have | diagnosis |
| The registry refuses the login; the message names `docker login ghcr.io` | diagnosis |
| Offline and the version is not in the cache | diagnosis |
| A required value is missing; all missing names in one message | diagnosis |
| A name in `values:` that the library does not know (a typo would otherwise be silent) | diagnosis |
| The library names no exact simplon version (at `build:library`) | diagnosis |
| A manifest value of an estate inside the library: `build:library` refuses `values:` and a carrier's address | expression rule, decided by Marco |
| A value the library calls secret stands in `estate.yaml` | expression rule, decided by Marco |

## Measured

A fixture product was packed as a wheel, pushed with `oras` to a registry on this host, and run with kernel 0.89.0 from
a directory that held only the pin and an estate file.

| Question | Result |
|---|---|
| Does the kernel run a manifest out of an installed wheel? | Yes, unchanged: `simplon.cli.product` with the package's directory as root |
| Does the kernel version follow from the library? | Yes, the wheel's requirement brought 0.89.0 |
| First start, second start | 8.2 s with an environment built from PyPI, then 0.5 s |
| Unknown version | refused, exit 1, the pin named |
| Old and new version on one machine | side by side, the pin decides |
| No network at all, version cached | runs |
| Registry unreachable, version not cached | refused, exit 1 |
| Private registry | refused without a login, works with the login `docker login` stored |
| Where do writes land? | **In the installed library**: the command's output and the kernel's own `build/tools/bin/oras`. With the library mounted read-only the command fails until it is given a work directory |
| A required value missing at `deploy:up` | refused and named, but after the registry was asked, and as a Python traceback |
| `--estate` with no estate directory given | a product command fails with a `KeyError` instead of a named refusal |
| An environment without `repository:` | the Portainer backend refuses it: today it can only name a repository to clone |
| Size | the wheel 3 KB, simplon with everything it needs 31 packages and 16 MB, 7 of them bound to platform and Python |

Not measured: a real private package in ghcr, Windows and macOS, a credential helper, and the container route.
The trial used a virtual environment instead of the kernel image.

## What is verified, and how

- Unit tests: the reader of `estate.yaml`, every refusal above seen red once, and that a value in the library is never
  used when the estate leaves it out.
- An end-to-end test with a fixture product: build, push to a registry in a container, run from an empty directory with
  the library read-only, then the same with the registry stopped.
- The same end-to-end test with a throwaway Portainer: `up`, `version`, `down`.
- By hand, once: a real private package on a machine without the product's repository. This closes the ticket.

## The steps

1. Kernel: `root` and `work`, and the missing-value refusal before anything else and without a traceback.
2. Kernel: the Portainer backend sends the compose file.
3. Kernel: `build:library` and `release:library`.
4. Kernel: `estate.yaml`, the launcher, `use`, `estate example`, `init --estate`; the end-to-end tests.
5. Release.
6. Product: declares its library and publishes it with its next release.
7. Estate: its repository changes to the two launchers and `estate.yaml`. Marco runs the first `up`.

Steps 1 and 2 are useful without the rest. Steps 6 and 7 are tickets in the product's and the estate's repositories.

## Decided on 2026-12-27

Marco took every recommendation.

| Question | Options | Decision |
|---|---|---|
| What does the first version cover? | (a) deployments through a kernel backend; (b) also a product's own lab | (a). A lab builds images from source and compares them with git, so it needs the checkout anyway |
| How does the compose file reach Portainer? | (a) the kernel sends it out of the library; (b) it is copied into the estate's repository and Portainer clones that | (a). No copy that can drift and no repository credential in Portainer. The price: Portainer shows no commit; the instance record names the library's version and digest instead |
| What does the operator's machine need? | (a) only docker; (b) docker or Python | (a). The kernel image fixes every dependency, a virtual environment takes what PyPI has that day |
| A product's own Python packages | (a) from PyPI at the first start; (b) as wheels in the package | (a), pinned exactly. (b) needs one set per platform; it comes back when an estate without internet asks for it |
| A secret written into `estate.yaml` | (a) refuse; (b) warn | (a). A secret that was committed stays in the history, and a warning comes too late |

## As built, where it differs from the text above

- The product named in the ticket is called suone since 2026-12-27.
- The address of a carrier's Portainer is an ordinary name in `values:` (`<url_from>_URL`), not a `carrier:` block: the
  manifest already derives the name, and one list is easier to fill in than two.
- `estate.yaml` starts with `library: <registry>/<repository>`; the first `use` adds version and digest. Without a digest
  the launcher starts nothing.
- One launcher, `<product>.sh`. A `.cmd` for Windows is not built: nothing here can run one, and an unrun launcher is no
  capability. It comes when an operator on Windows asks for it.
- `build:library` takes `environments`, `describe`, `commands` and `files`; the list of what is packed stands in the
  command's `with:`, and there is no new artifact kind (`directory` holds the wheel and a note a shell can read).
- `build:library` also refuses a compose variable the environment does not declare, with a default or without: a default
  in the file would be a value of an estate out of the library.
- A stack Portainer cloned takes the text with the next `up`. The first build refused it and asked for a `down`, on the
  assumption that Portainer keeps its record of the repository. Measured on 2.27.0, 2.33.0 and 2.45.0: it drops it, named
  volumes stay attached, and anonymous ones are left behind, as with every deployment through Portainer.
- The Docker environment of the Portainer and whether its certificate is checked are the estate's
  (`<url_from>_ENDPOINT`, `<url_from>_INSECURE`), named by `from_estate:` in the packed carrier.
- The product's files lie in a folder of their own in the wheel, so none can take the name of the manifest there. Only
  files git tracks are packed, and of the code the modules the commands import. The build starts the library once.
- `up`, `down`, `stop`, `start` and `run` leave a stack alone that is recorded for another estate or environment; another
  product is a warning, since a renamed product finds its own stack like that.
- The Portainer route that sends a text returned before the containers were up, and so before a failure was known. The
  end-to-end test found it; `deploy up` waits now, as it does for a repository.
- `deploy up` in a library deploys the library's own version, so the image and the library are published under one tag.

Measured with a real registry, a real Portainer and a machine that had docker, curl and a shell, but no python. Still not
measured: a private package on ghcr.io, a real credential helper, macOS.

## Rejected

- The user copies files from a release into the estate's repository. It works today, and every copy is a second source.
- An image that holds only the wheel, fetched with `docker pull`. It would need no `oras`, but the way is decided. It
  comes back if a credential helper turns out not to work with `oras`.
