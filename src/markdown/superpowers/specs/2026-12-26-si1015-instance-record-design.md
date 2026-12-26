# One record of what runs (si#1015, si#684)

Decided by Marco: the record lives at the target, as labels on the containers (2026-12-25), and for a Portainer stack as
the stack's variables (2026-12-26). Rejected: a file on the
host that ran `up` (another machine or CI does not see it, and it ages), and both together (two sources that disagree).

## Measured on 2026-12-26

| Backend | Who creates the containers | How the kernel finds them today | What is recorded |
|---|---|---|---|
| one container (`tasks/dockercontainer.py`) | the kernel, `docker run` | the declared name | nothing |
| devcontainer (`adapters/devcontainer.py`) | the devcontainer CLI | the CLI's own label, the workspace folder | nothing |
| Portainer (`adapters/portainer.py`) | compose, from the product's document in its repository | `com.docker.compose.project=<stack>` | the version, as the stack variable `SIMPLON_VERSION` |
| containerlab (`adapters/clablifecycle.py`) | containerlab, from a topology the product rendered | a name prefix the product hands in | nothing |
| a product's own backend | the product | the product's way | nothing |

- `docker.lifecycle_args` already writes `simplon.run` and `simplon.instance`, on the short-lived containers of a run.
  They mean "a run left this behind" and are swept, so an instance must not carry them.
- netctl collects its lab's logs by name prefix, gzipped, and never turns the run red.

## The record

`product`, `environment`, `backend`, `version`, `started` (UTC), and where they exist `instance` and `estate`. The
estate is its name, never its path or content: labels are readable by everyone who can ask docker.

As labels: `simplon.deployment=<product>/<environment>[/<instance>]`, which is what a search filters on, and one
`simplon.deployment.<field>` per field. One module, `adapters/instancerecord.py`, spells, writes and reads them.

## Where it is written

- **One container:** `--label` on `docker run`.
- **devcontainer:** measured first whether the CLI takes labels without changing how it finds the container again. If
  not, the version is always the working tree, and the environment is what the workspace folder says.
- **containerlab:** through the topology's own labels. To measure: whether `topology: defaults: labels:` reaches every
  container, and whether the kernel adds it to the rendered file or hands it to the template.
- **Portainer:** the containers come from the product's compose document, and the kernel does not rewrite a document
  Portainer clones itself. So the record is the stack's variables, where `SIMPLON_VERSION` already is, and the
  containers are found by compose's project label. It is still at the target and still goes with the stack.
- **A product's own backend:** `instancerecord.labels()` hands it the labels to put on. A backend that does not is
  "running, not recorded".

## Who reads it

- `status` prints the record beside what the backend says.
- `down` needs no `--estate`: it reads it. Without a record it works as today.
- `monitor:collect-logs` (si#684) selects through it.

## Outcomes

- Nothing found: named, rc 0.
- Found, but nothing could be read: red, each one named (Marco, 2026-12-08).
- Docker or Portainer did not answer: red, and never "nothing runs".
- Found without a record (started before this release): "running, not recorded". `up` writes it the next time.

## Not in this part

- Refusing `up` over an instance that runs with another estate: no product asked for it.
- Targets without containers (a client install, dev servers): a client install is one directory per version already, and
  dev servers end with their command. Neither gets a record until something needs to read one.
