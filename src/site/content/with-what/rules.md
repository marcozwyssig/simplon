---
title: "The rules"
weight: 5
aliases:
  - "/building/rules/"
---

## The six, at a glance

| the rule | what it means in one line |
|---|---|
| [A missing tool is not a failed tool](#a-missing-tool-is-not-a-failed-tool) | A step that shells out has three outcomes, not two, and "not installed" is its own verdict. |
| [A container that writes into a mount runs as `--user`](#a-container-that-writes-into-a-mount-runs-as---user) | Whatever uid the image runs as is the uid that ends up owning your files. Pass `--user uid:gid`, always. |
| [The catalogue travels inside the package](#the-catalogue-travels-inside-the-package) | A package resolves its own data as package data, never by counting directory levels up to a repository root. |
| [A group with no commands does not appear](#a-group-with-no-commands-does-not-appear) | Your own empty group is a load error; a catalogue group you never mention is dropped silently. Who promised decides. |
| [A name collision breaks loudly](#a-name-collision-breaks-loudly) | Two different bodies on one command name stops the load and names both. `override: true` is the explicit yes. |
| [A step runs `sys.executable`, not `python`](#a-step-runs-sysexecutable-not-python) | A planned step is spawned with the interpreter that is running, by absolute path. |

Each of the six below carries the **mechanism** that forces it and a closing check you can run in
ten minutes. [What a rule costs, and how many there are](#what-a-rule-costs-and-how-many-there-are) is
the arithmetic behind the number six.

---

Everything else on this site can be derived. The command reference is read off the assembled
application; the manifest's shape is in the loader; the environment gate is in the dispatch. This
chapter cannot be derived from anything, and that is exactly why it exists.

These are the rules the kernel is designed by. Each one is here with the **mechanism** that forces it -
what happens, in what arrangement, and what the program does about it - because a rule without its
mechanism is an opinion, and an opinion is the first thing somebody argues away at four in the
afternoon.

Each rule ends with a way to check whether your own code has the same shape. That is the point of
writing them down: not that these six things happened, but that you can find out in ten minutes whether
the seventh is sitting in your own tree.

---

## What a rule costs, and how many there are

Before the six, the thing they are all a means to.

Simplon exists to give a delivery pipeline **clear structure**, **extensibility** and **reusability**.
Those three are the point; every rule below is a means, and a means that costs more flexibility than it
buys is a bad one. The risk is not any single rule - each one arrives with a measured cause and looks
obviously right on its own. The risk is the **sum**, because nobody ever measures a sum.

So it is measured here, and the measurement is the reason this section exists.

### Not every refusal costs anything

Three kinds, and lumping them together is what makes a count frightening for no reason.

1. **Diagnosis.** The manifest is broken, inert, or says something that renders nowhere, and the refusal
   says where. It takes nothing away - without it the failure would be silent, which is the defect this
   kernel spends most of its time hunting. *Example:* a coordinate the catalogue does not carry.
2. **Self-binding.** The kernel subjects itself to a rule it imposes. Costs a product nothing.
   *Example:* the placement rule below checks over the **merged** tree, so the catalogue's own placements
   are ruled on beside the product's.
3. **Expression rule.** A product may no longer say something it could have said - the refused manifest
   would have produced a working product, just a different one. **Only this kind costs flexibility.**
   *Example:* a phase name in a coordinate *is* the placement, so `build:image` cannot sit under
   `release`.

The question that sorts a refusal is therefore not how strict it feels but: *would the refused manifest
have produced a working product?* If no, it is diagnosis. If yes, it is an expression rule and it owes
an argument.

### The count

| kind | today | what it costs a product |
| --- | --- | --- |
| diagnosis | 777 | nothing - the declaration had no working meaning |
| expression rule | 111 | something it could otherwise have said |
| **all load-time refusals** | **888** | |

si#1499 added nine diagnoses with `documents:` and took one away with `doctoolchain_version:`. The section names no document,
has a key or a format nobody reads, or a path outside the product; a file it names is not there; or the product still has
the key or the `docToolchainConfig.groovy` the section replaced. None of them could have been rendered as written.

si#848 added two diagnoses: `ci: python:` on a command whose Python comes from an image, and on an aggregate with such a member. Every
cell would test with the image's one Python, under the names of several.

si#1469 added five diagnoses around `flow:` and struck one. A stage without a version is no longer refused: it is started by hand. The new
ones: a `depends_on:` that names no command, one where nobody can say whether anything runs there yet, a product without the command that asks
it, a value whose name GitHub does not take, and an input of the product by the name of one the kernel writes.

si#1296 added two diagnoses: `test:denylist` over an artifact that `artifacts:` does not declare, and over one that has nothing on this
machine to read.

si#450 added two diagnoses and one expression rule around `level:` and `type:`, what a test looks at and for what. The
expression rule: **every test says both**, since a report leaves out what it cannot place. The same refusal names a word that
is no level or type, or is there twice, so that one run lists everything there is to write. The diagnoses: either key on a
task that only plans others, and a `test:suite` that runs neither an entry of `suites:` nor directories of its own.

si#1451 added four diagnoses and one expression rule for `token_reads:`, what the run's token reads for a task. The
expression rule: **a write is refused there**. GitHub would grant it, but a job that may write is derived from a command of
the catalogue, and one of a product's own that has to write stands in a job the product writes itself.

si#1422 added six diagnoses and one expression rule around `words: 2`, the line that says which words a manifest is written in. The expression rule: a
manifest without it, whose old words could still be told by their places, and would then stay beside the new ones for ever. The diagnoses: a number this
simplon does not know, one that is a text (`words: "2"`), and beside the line each of the three old words, which nothing reads. The last is a coordinate that got another name, `docs:site` for one: nothing
is behind the old one, and the message says the new one. The names moved into `build:` and `support:`, so the rule about a coordinate's group now
holds them too, with no rule added.

si#1418 added one diagnosis and one expression rule around the page `build:cli-reference` and `build:acceptance-page` write: an artifact bound to it that names
no `path:`, and that artifact beside `with: output:`, which says the page's place twice. No reachable manifest writes the second: the port is new.

si#1436 added five diagnoses around `ci: take_over:`. The switch is a boolean, since a quoted `"false"` would switch it on; a command's
`ci: after_take_over:` is `true` or left out; each is refused where nothing reads it; and so is a command that runs after a takeover
and takes a file from one that does not.

si#1486 added one diagnosis: a command's `ci: registry:` is `true` or left out.

si#1419 added seven diagnoses around the `sites:` of an environment: nothing under it, a site that is no mapping, sites in a site, a name
that two entries have, a name YAML reads as a number or a flag, a `default:` that names an environment with sites, and the key `cd: site:`, which nothing read. That `myctl prod`
is refused when `prod` has one site only is a rule of the command line and not of the manifest, so it is not counted here: a script that
says `prod` would break on the day the second site comes.

si#1190 added one expression rule: a command that opens pull requests runs on a `cadence:` and nowhere else in CI. `ci.yml` and a gate run
the code of a pull request, and what that opened would come from code nobody merged; a `ci: prepare:` command runs in every job.
**Rejected:** letting it run on `main` alone, which is a second condition in one file for a wish no product has; the first one that has it
reopens this.

si#1409 added five diagnoses and two expression rules around a carrier's `proxmox: firewall:`. The diagnoses: a rule without ports or without a network
Proxmox takes. The expression rules: a key a rule does not take, and a firewall that lets nobody in at port 22 or 9443 of a carrier the
kernel installs something on. At 22 it could install nothing; one shut at 9443 would work where Portainer is reached some
other way, and opens that port for one machine. **Rejected:** working out this machine's own address and refusing rules without it. A
router on the way changes the address, so it would refuse firewalls that work; the run asks the container instead.

si#1410 added one diagnosis: `insecure: true` beside a `ca_file:` on a carrier's `proxmox:`, where nobody would ever ask the authority.

si#1408 added three diagnoses around the paths of a name: a path that is none, a mapping that is none, and paths or a login beside an `https_port:`, where the proxy
sees no request. It added four diagnoses and one expression rule around `login:`: one without an address, a list that is none, a header that is none, a flag that is none, and a
key it does not take, since `login:` with a misspelt exception would lock people out silently. It added nine diagnoses and one expression rule around the certificates of a carrier's shared proxy: what could get none, a name nobody
makes one for, a package server without them, and a key `certificates:` does not take.

si#1393 added fourteen diagnoses and two expression rules around `nexus:`, the network's package server on a carrier. The
diagnoses: a server nothing could be set up from. The expression rules: a key an added repository does not take, and an
upstream address with a login in it, since everybody in the network may read what the server copies.

si#1053 added two diagnoses around `layout: python_roots:`: a value that is no list, and a directory whose name a launcher cannot write.

si#1149 added six diagnoses and six expression rules around `build:library`. The diagnoses: a name nothing declares, a
manifest without a deployment to pack, and a release that pushes the library before the image it deploys. The rules: a
library deploys through the backends `portainer` and `docker`, an environment in it has no `proxy:`, whose host is an
address of one estate, one for Portainer brings its compose file along instead of naming a repository, and a host address
in `ports:`, a path on the host in `volumes:` or in `directories:` is read from a variable, since it is a place of one
estate.

si#1149 added one diagnosis: a carrier's `from_estate:` that is neither true nor false.

si#1149 added three diagnoses around `compose:`, the file the kernel sends to Portainer itself: a value that is no path,
one beside a `repository:`, and one on a backend of the kernel that sends none or without a `stack:`.

si#1321 added three diagnoses around a release aggregate's `ci: { native: }`: a platform GitHub hosts no Linux machine for,
a platform nothing in the release is built for, and an image with more than one platform left for the `artifacts` job,
whose archive and test record would then hold two builds under one name.
Four more name what the release aggregate plans and that machine cannot do before `release`: a push without `archive:`, a mount
of a path another job makes, a copy out of the published image, and an input `release` makes.
A tag or a package listed before the build is not refused, because such a release works: it is out before the parts are joined. **Expression rule:** a
command pinned to the platform and listed after the push. It would run before the push, so as a check of what was published
it would be green about nothing. One that needs only the build would have worked, and moves up in `depends_on:`.

si#1056 added one diagnosis: a `release:image` of an image that has a `local:` name and no `registry:`.

si#1360 added one diagnosis around an image's `secrets:`: a value that is no variable's name, a token written there
included (the message does not repeat it).

si#1389 added one diagnosis: a workflow file over 500 KB, of which GitHub starts no job.

si#1371 added two diagnoses around a `kind: file` entry's `executable:`: a value that is neither true nor false, and the
key on an entry without `url:`, which nothing reads.

si#1338 added eleven diagnoses and one expression rule around `proxy:`, the name an environment is reached under. The
diagnoses: a name, a port or a network the proxy could not serve, a name nothing would register, and one name for two
environments. The expression rule: a key the block does not take, since a misspelt `networks:` would let every client in.

si#1324 added two diagnoses around `suites: logs_command:`, the command that collects the logs between a lab's test
phases: one that names no command of the manifest, and one without `suites: logs:`, the directory it leaves them in.

si#1334 added one diagnosis: a product with a firn model and a job that starts its launcher on GitHub's macOS or
Windows. Every start runs a Linux container to read the model, which such a machine cannot. Since si#1458 a Linux job of the
run hands such a job the manifest, and what is still refused is one that says `checkout: false`: the manifest goes into the
checkout the kernel makes.

si#1057 added two diagnoses around a `kind: file` entry's `token_from:`: a value that is no variable's name, a token
written there included (the message does not repeat it), and a `url:` that is no release asset on github.com, which no
token is ever sent to.

si#1299 added four diagnoses and two expression rules around a `kind: file` entry's `mirrors:`. The diagnoses: an empty
list, a mirror written twice, a mirror that is not https and so could never be fetched, and a malformed url, `url:`
included. The expression rules: `url:` written again as a mirror, which would be a retry, and
the last source is already asked again (si#1444); and beside `version_from:` a mirror without `{version}`, which works until the
version moves and then delivers the old archive as the new version (the si#493 defect). Both bind the kernel's own
manifest with the product's.

si#1223 added one diagnosis: a job declared under `workflows: release:` named `refresh-pages`, the name of the derived
job that starts pages.yml once the release has published what the website includes. GitHub would keep one of the two.

si#1163 added one diagnosis: a `with: also:` of `release:image` or `release:artifact` that is no list of non-empty
strings. `also: latest` is a string, and the publish would have set one tag per letter, green. Measured over the ten
reachable manifests: none is refused.

si#1311 added two expression rules. An artifact that crosses from one job to another may not have a `path:` that covers
what the consuming job runs (the checkout itself, `.git`, or the directory of the programs the kernel fetched), because
what another job wrote would then be run there; no reachable manifest declares one. And a `toolchain:run` command in a
job that can publish declares its output under `produces:`: it runs there in a throwaway copy of the tree, from which
only declared output comes back. Measured over the ten reachable manifests: one command, firn's `build image-fixture`,
and its fix is two manifest lines.

si#1315 added no refusal and widened one: `release:nuget` compares what it pushes with the test record now, so a
release command on it that binds no test result is refused when the manifest loads, as for `release:maven`. Of the ten
reachable manifests one places the command, firn's, and it binds the record.

si#1239 added one diagnosis: a snapshot version handed to `test:maven` or `release:maven`, which Gradle stages
under timestamped names, so no test of it could be green and no release could publish it.

si#1268 added four diagnoses. `build:homebrew-binary-formula` and `test:homebrew-binary-formula` refuse when
they bind no artifact, or one the manifest does not declare; when the binary's `platform:` is one Homebrew does
not run on; and when the formula artifact's path is not a formula file name.

si#1248 added two diagnoses and four expression rules around `advisory: true`, the command key that has a derived
job run a leaf where it stands, report its verdict and not depend on it. The diagnoses: an `advisory` that is not
true or false, and one on an aggregate, which has no step of its own to tolerate. The expression rules, both held
over the merged tree: `advisory` beside `before_all` on one command, which would have rendered as `before_all`
alone, and a command that is not advisory depending on an advisory one: consuming what it produces, which would have
run on what a tolerated red or a skipped run left (Marco, 2026-12-18), or following an advisory deploy, which every
later leaf of the job waits for, so a tolerated red one would skip them and end green. The fourth is `advisory` on a publishing leaf:
a release whose publish is tolerated is no release (Marco, 2026-12-18).

si#685 added three diagnoses, all in what `release:asset` would attach before GitHub is asked: a host its
`{os}`/`{arch}` words do not name, a source that matches no file, and an asset name GitHub would store as another
or that two files share. A fourth is an absolute `source:`, which has no meaning under the product root, and a fifth an `assets:` entry
whose `draft:` is neither true nor false; the refusal
`draft: true` exists for (no draft for the tag, or a published one) is decided on GitHub's answer, at run time.

si#1164 added one diagnosis: a release promotion leaf, which runs in a job of its own from a fresh checkout, whose
command declares an input port the task leaves unbound - what the command reads there would never reach the job. A
product command that declares no input port says nothing the kernel can read, and still derives green: that limit is
stated, not refused.

si#1216 added one expression rule: a `--tag` handed to `build:maven-pack` or `release:maven` is a release tag
`vX.Y.Z` and publishes `X.Y.Z`, or it is refused, because a published Maven version cannot be taken back.

si#1194 added one expression rule: a `runner:` command (what a CI host needs) is placed under `support runner` and
nowhere else. It widens si#34's placement rule by one namespace, which names a nested group rather than a top-level
one; measured over the ten reachable manifests first, with no violation.

si#447 added three diagnoses: `build:compile` bound to no binary or to one the manifest does not declare, and a
binary whose `platform:` is no `<os>/<arch>` the body can hold the compiled file's header to.

si#686 added two diagnoses: `test:host-file` bound to no file, or to one the manifest does not declare, read as
`build:image-file` reads its file entry. (`build:native` read the same way until si#1233 merged it into
`build:compile`, which reads its binary through si#447's three; the count did not change.)

si#1181 and si#1182 added two diagnoses and widened one. A leaf that plans (si#1126) cannot name the release
bundle, and the load now says so with the two-word form as the way out, before the port refusal that named none.
The tag after `release:github-publish` was refused for a release aggregate only; it is refused for every command
that plans, because the publish refuses the missing tag whatever planned it, and a fold of `release:tag` runs its
own command last. And a `build:image-file` handed the release tag before the `release:image` it reads is refused: with
a tag it reads only the published image, so it was red on every real release.

si#1180 removed ten diagnoses and added one, nine fewer: the kernel derives no publish.yml any more, so the
refusals of `ci: { publish: }`'s derivation went with its generator (si#994's eight, si#1098's two), and the key
itself is refused at load with the way out - release.yml, which runs the complete test through the nightly
before anything is published (si#1167).

si#1127 added two diagnoses: an image entry's `visibility:`, which `release:image` holds the ghcr.io package to
after the push, is `private` or `public`, the two GitHub answers, and is declared only where the registry is
ghcr.io, since anywhere else no package could be asked and the key would stand unheld.

si#1155 moved two diagnoses and counted four. The generated task module renders `passes:` and a leaf that plans
now, so its two refusals that sent such a command to the reflective assembly are gone; what the assembly refuses
of `passes:` is reached when the module is generated as well, and so is counted: a passed name no planned leaf
takes, or one a leaf that plans does not take itself, a flag, and a passed parameter spelled in a Typer default.

si#1024 narrowed two expression rules si#1010 counted to their cause. An artifact name crossing between jobs is now refused
exactly where upload-artifact refuses it, its own list of characters pinned against the action's source, and the
archive it crosses in gets an encoded file name, so no shell or glob reads more into the name. A `params:` value
read from a variable no `env:` of the workflow sets is no longer refused at all: the generator cannot prove a
variable unset (`HOME`, `PATH`, a self-hosted runner's own environment, `$GITHUB_ENV`), so the line it writes
lets the shell decide, and the step stops red on the runner where the variable is unset. Two diagnoses came
with it: a crossing artifact name holding a `${{` expression, which GitHub would evaluate in `with: name:`, and
an unseen variable on a step whose shell is not bash or sh, where that guarding line cannot be written.

si#1075 added two diagnoses: `ci: main_queue:` is `each`, `single` or `max`, since a typo would keep one CI run
per push without a word; and the key is refused beside a declared `workflows: ci:`, where it shapes nothing the
kernel derives.

si#1026 added a diagnosis: an owner-wide `token: app` leaf whose `owner` is no GitHub login.

si#1058 added four diagnoses and an expression rule. The diagnoses: `ci: trigger:` is `pull_request` or `push`,
since a typo would keep the pull request trigger without a word; the key is refused beside a declared
`workflows: ci:`, where it shapes nothing the kernel derives; a gate's `synchronize:` is a boolean, since the
string `"false"` would read as true and run the gate on the pushes it was written to stop; and `synchronize:` is
refused on a gate whose file the product writes itself, where it shapes nothing. The expression rule refuses
`synchronize: false` on a gate with no `label:` (Marco, 2026-12-12): the gate would run on opening and reopening,
but nothing could give a later head a run, and a push bringing the gate's paths would merge on CI alone (measured
in the review of #1116). netctl accepts a gap of that shape for its lab and keeps the label to close it. It binds
the kernel with the product, refuses no reachable manifest (none wrote `synchronize:` before), and reopens when a
product asks for a paths-only gate that runs once per pull request.

si#864 added three expression rules and reworded a fourth. A `workflows:` entry that writes `jobs:` or `on:` must
say `exception: "<why no datum expresses it yet>"`: the kernel derives the workflows, and what it does not derive
is a counted Exception, never a quiet override. `handwritten:` is folded into that word and fails loudly by name.
The empty `exception:` is refused as the empty `handwritten:` was, and one that is no string (`true`, a list)
as no sentence. A declining `exception:` (no `jobs:`) beside any key but `path:` is a diagnosis: nothing would
read that key. The expression rules bind the kernel's own manifest, whose
hand-off canary carried the first Exception until si#1119 retired it. How many Exceptions the products of one owner
hold, `support:workflows-census` measures for that owner.

si#1098 added an expression rule and four diagnoses with `cadence: tag` beside `skip:`, a leaf that no ci file
runs and release.yml does. The expression rule refuses `cadence: tag` without `skip:`, on the ground `ci: false`
is refused: the leaf would run on the tag all the same, and say nowhere why no ci file verifies it. It binds the
kernel's catalogue too, as the skip's own rules do. The diagnoses refuse such a leaf that release.yml does not run
(nothing there consumes what it produces, or it is attended), since it would run nowhere; one where no release.yml
is derived, since the key shapes nothing the kernel derives; and a publish aggregate that consumes what only such a
leaf produces with no `registry:`, since a publish run never runs it; and a publish aggregate that plans such a leaf
itself, since the two declarations contradict.

si#1093 added one diagnosis for what a release consumes, nothing on the tag builds and no registry holds, such as
the record of a check whose command says `ci: { skip: }`: the consuming step would fail on a missing file, and
the refusal names each producer left off the tag and why, where `handoff.plan` refused the same workflow later
without saying why.

si#1094 added one diagnosis: an `archive:` on a `build:image` whose `with:` pins one platform of several it
declares. Such a build writes no archive and exits 0, so the push that reads it fails a job later;
`ci: { params: { platform: } }` narrows ci.yml's build alone and stays allowed.

si#1084 added one diagnosis with the `artifacts` job's own time limit, `ci: { artifacts_timeout_minutes: }` on
the release aggregate: where no CI leaf is rebuilt on the tag, the release derives no `artifacts` job and the key
would shape nothing.

si#1060 added one diagnosis with the hidden root shortcut a subgroup's command now gets, its subgroup and name
(`support git commit` is `git-commit`): a shortcut spelt like a top-level group would put two commands on one
word of the command line, and Click would keep the group and drop the shortcut without saying so.

si#1064 added two diagnoses with a promotion job's own time limit, `ci: { timeout_minutes: }` on a publishing
command of `ci release`: another key there shapes nothing, since the job runs on the release job's machine and a
derived CI never runs the command, and the key on a command the release derives no job for would shape nothing
either.

si#1076 added one diagnosis with `ci: runner:` written with no value on a release or gated aggregate: the kernel
read the blank key as github-ubuntu and moved the job off the product's runner without a word, so the way out is
to name a runner or drop the key.

si#1049 added one diagnosis with `ci: runner:` beside a gate, the machine of the gate's gated job: on an aggregate
without a gate, alone or beside a matrix axis, no derived job reads it, so it would shape nothing. Since si#1167
`runner:` beside `cadence:` alone is read too, the machine of the scheduled aggregate's job.

si#992 added two diagnoses with `ci: prepare:`, the commands every derived job runs before its leaves: a value
that is not a non-empty list of command words names nothing to run, and a word the merged tree does not hold
would render a preparation step that fails on every run, with every leaf after it skipped. si#1370 added a third:
a prepared aggregate runs as one step, so two leaves that set one variable to two values cannot both be right.

si#1010 brought the rendering of a workflow into the count. A workflow is rendered from the validated
manifest, which neither seam hands on, so what the kernel refuses while it writes one was invisible to the
census: the artifact hand-off between jobs, a step's `params:` against the command it runs, the GitHub App
token step, a rollout stage against the environment matrix, and the read-back of the rendered file. Each
is decided on the manifest with nothing running, so the census now walks from the rendering too. No message
changed and no rule was written. All are diagnoses but four **expression rules**. Two are on the App token
step (si#534): an aggregate step that runs a `token: app` leaf among others (one `run:` line would hand the
token to every leaf), and a step that sets `GH_APP_TOKEN` in its own `env:` beside `token: app` (the minted
token would replace it silently). What they cost, measured 2026-12-08 over the ten reachable manifests:
nothing, since none writes `token: app` or `GH_APP_TOKEN`; the one `token: app` leaf is the catalogue's
`release:homebrew-tap`, which simplon runs as its own step. Two are checks narrower than their cause, so some
inputs they refuse would have worked: an artifact name outside letters, digits, `.`, `_` and `-` crossing
between jobs (upload-artifact rejects only `" : < > | * ? \ /`, so `app+checked` would cross), and a
`params:` value read from a variable no `env:` sets and outside `GITHUB_*`, `RUNNER_*` and `CI` (`HOME` is
set on every runner). What they cost, measured 2026-12-09 over the same ten manifests: nothing. No artifact
name falls outside the narrow set, and every `params:` value read from the environment names
`RELEASE_VERSION`, which an `env:` sets. All four bound the kernel's own release workflow too; si#1024 then
narrowed the last two to their cause (above). The
refusal to overwrite a file the kernel did not generate sits one call above the rendering and stays outside
the count: it is decided on disk. The same change counts the other generator the validated manifest feeds,
the rendering of a product's task modules: a command name that is no Python identifier, a value with no
Python literal, two commands rendering one function, a parameter both pinned by `with:` and described in
`params:`, an undeclared group selected for generation, and a `passes:` aggregate a generated module
cannot dispatch. All of these are diagnoses: the module would not parse, or would dispatch or describe the
wrong thing.

si#1313 raised the count without one new rule: the census now sees refusals that were always there. An
environment's `servers:` is kept as written when the matrix is read and ruled on later, where the dev servers
start, and the walk lost the value on the way. It now follows a value carried on a field nobody has read yet. Most
of what came in is diagnosis: a server with no `argv:`, a port that is none, two servers on one port. The
**expression rules** are three: an unknown key of a server, a `cwd:` outside the product root, and a `venv:` outside
the server's `cwd`. Each could have started. Measured 2026-12-23 over the ten reachable manifests, only biz-cockpit
declares `servers:` and it violates none of them. The last two keep
a manifest from deleting another project's venv outside the product: a venv that is not healthy is deleted before it
is rebuilt, and it lies under the server's `cwd`.

si#1303 changed the count without changing a refusal. A refusal raised in an `except` is either the same failure
said again, or a diagnosis of its own that starts from a foreign exception (a number that is none, a file that is
no YAML). The census now tells the two apart by what the `try` can raise instead of by one name, and it found one
refusal counted twice: a report upload that repeats what `suites: reports:` was already refused for. So the total
went down by one and no product may say anything new. On a `with:` value the same reading adds a refusal to the
printed set that was in neither: an `allow` pattern of the denied-words check that is no regular expression.

si#1016 added one diagnosis and no expression rule, by moving a refusal from run time to load: `archive:`
bound on `build:image` or `release:image` beside an image that declares no `platforms:`. The body refused it
when it ran (a single-platform build makes no index to archive), after a generation that was green and a CI
that would have been red on every push. The message names the way out, `platforms: [linux/amd64]` on the
image's entry.

si#883 added four diagnoses with `cd: estates:`: a section that is not a mapping, `paths:` missing or empty,
a path that is not a file path, and an environment's `estate:` naming an estate `paths:` does not declare.
Each names a manifest from which no run could resolve the estate it asks for.

si#1224 added two diagnoses when a run started taking the estate its environment declares (`estate:`)
whenever it names none. An explicit `--estate` or `DELIVERY_ESTATE` that contradicts that `estate:` is
refused: the run is handed two estates for one deployment, and either answer deploys somewhere one source did
not name (Marco's decision on #1231). And `SIMPLON_ESTATE`, the name si#883 shipped, is retired for
`DELIVERY_ESTATE`, which the launcher's container route forwards by its namespace, and `SIMPLON_ESTATE_FILE` for
`DELIVERY_ESTATE_FILE` with it: nothing reads the old names any more, so a value left under one would be
ignored and the environment's estate deployed in its place; one refusal names either, and the launchers print the same sentence before they pick a route, because the container route forwards neither name. Each sentence names the way out. Measured 2026-12-15 over the ten reachable manifests: none declares
`cd: estates:` or an `estate:`.

si#994 added eight diagnoses with `ci: { publish: }`, the publish workflow of a commit that is not a release:
a trigger the derivation has no reading for, a `ci:` key beside `publish:` that would shape nothing, an
aggregate that passes no `tag` or plans no publishing leaf, a push publish with no CI workflow to wait for, a
planned leaf a publish would skip, a job name GitHub keeps once, and a `workflows:` entry of the same name. si#1180 removed them with the generator.

si#880 added five diagnoses and three expression rules with `backend: docker`: an environment key no reader
reads (the list is derived from `parse_data`'s reads), and the shape of the `container:` block.

si#881 added two diagnoses with `backend: dev-servers`: an environment with that backend and no
`servers:` has nothing to start, and `servers:` on another backend the kernel ships is read by nothing.

si#928 brought the fronts of the command bodies into the count. A body that read its manifest section
itself - `artifacts:`, `releases:`, `tracker:`, `instance:`, `cd:` - and refused on what it found was
invisible to the census; each now hands the document to a named reader, and the walk reaches it. No message
changed and no rule was written: the count grew by refusals that were always there. Most are diagnoses (an
entry that is not declared, a key a command needs, a version that is no version). The expression rules among
them, each weighed in the census: a NuGet or Maven `registry:` that is not GitHub Packages (a foreign feed would
have taken the package, and a GitHub token with it), a NuGet `path:` outside the output root (a pack empties
its path first), `deploy:dev-servers` with a non-local environment selected (the servers would have started
anyway, mislabelled), and a `releases: page:` outside the product root. None of the reachable manifests
violates any of them. A refusal decided on a `with:` or `params:` value handed into a command body is outside
the count by rule; the census computes that set and prints it rather than leaving it uncounted quietly.
One refusal on a `with:` value is an expression rule and is weighed in the census by name (si#1262):
`build:editor-binary` refuses an `image:` that is not `firn-builder:vX.Y.Z` as "cannot tell whether it carries
`--only`", although such an image might have built. No reachable manifest violates it; it reopens when a
product places the command with a digest-only or non-firn-builder image.

si#888 made the census follow a function imported with `from ... import` and called bare, as it already
followed `module.function(...)`. The count grew without a rule being written: the path refusals of
`layout.validate_relative_dir` (diagnosis), which `outputs:` reaches, and `clitaxonomy.merge_trees`'s
refusal of a group declared in both the catalogue's and the product's `taxonomy:` (an expression rule on
the platform/product seam, shadowed at load by the refusal of a product `taxonomy:`).

si#789 added two diagnoses. A job declared under `workflows: release: jobs:` named `artifacts`, the name of
the derived job that runs the release's producers on the tag: beside the derived one under the same key, one
of the pair would be silently replaced. It is refused whether or not anything is selected for that job. None
of the reachable manifests declares a release job by that name (measured 2026-11-27). And a producer selected
for that job whose command cannot run without a parameter that only its `ci: params:` binds: the job does not
apply them, so its step would be red on every release (si#903's check, on the tag).

si#858 added a command's `ci: { skip: "<reason>" }`, the opt-out from the derived CI. **Expression rules:**
a boolean `ci:` (`ci: false`) and a skip with no reason (missing, empty or not a string). Both would have worked, and both say nowhere why
a leaf is not verified, which is the one thing a reader of the opt-out needs. **Diagnoses:** a `ci:` that is
some other non-mapping, a key under it other than the ones it reads (`skip` and si#860's `cadence`,
`platforms`, `python`, `timeout_minutes`, `emulates`, and si#863's `params`: a typo would be ignored and the
leaf would run as if it
were not written), and any of them on a command no derived CI selects (outside `ci build`
and `ci test`): there the key would do nothing, since a derived CI runs only those leaves. On an aggregate si#861
reads `gate:`, `cadence:` and `timeout_minutes:`, si#993 adds a matrix axis (`platforms:` or `python:`, and
si#1018 `routes:`) in place of `gate:`, si#1018 `env:` beside either, si#1049 `runner:` beside a gate, and any
other key does nothing. si#1167 struck the refusal of `cadence:` alone on an aggregate (with neither a gate nor
an axis): it now derives the aggregate's own scheduled file, the nightly every product runs, and `runner:` stands
beside it as beside a gate. What stays refused is `timeout_minutes:`, `env:` or `runner:` with none of the three,
a diagnosis: no job of the aggregate's own exists for them to shape. It added one **expression rule** (Marco's
second clarification, 2026-12-13: the nightly publishes nothing, only the release does): a member of a scheduled
aggregate that could still write is refused. The file's token has no write scope by construction, but a member, or
a `ci: prepare:` command, which runs as a step of the same job, could still write: a command that `publishes:`, a command
the catalogue gives a write scope, or `token: app` bound to one repository (which mints `contents: write`). An
owner-wide App token is read-only and stays allowed. Not enforced: `env: pass:` secrets a member is handed, whose
reach the kernel cannot know. Measured 2026-12-13 over the ten reachable manifests, one member of an aggregate with
a `ci:` passes secrets: asbundle's `install-plugins` (in `build cells`, `cadence: manual`) passes vendor download
credentials, a read that a blanket refusal would forbid. The run could have worked. The rule binds the kernel's
catalogue too. What it costs: nothing, measured over the ten reachable manifests, since no aggregate could hold
`cadence:` alone before. It reopens if a nightly is ruled to publish.
A further diagnosis refuses `cadence:` written with no value alone on an aggregate, which names no time to run.

**Rejected: accepting `ci: false`.** It reopens if a product shows a skip whose reason is the same on every
line.

si#860 added the variant keys beside `skip:`. **Diagnoses:** a value of the wrong shape (a cadence that is
neither `nightly`, `manual` nor a five-field cron, a cron field outside cron's alphabet, a platform cell the
kernel does not carry, an unquoted
Python version YAML has already read as a number, a time limit that is not a positive whole number, an
emulation not spelt as buildx spells it), `skip:` beside a variant key, which would shape a leaf that does
not run, and an empty `ci: {}`, which says nothing. **Expression rules:** `platforms:` with `python:` on one command (a leaf, or since si#993 an aggregate), a cross product of cells and versions
nobody has measured a need for, and `platforms:` with `emulates:`, since a macOS or Windows cell has no binfmt
to register an emulator with and a native `linux-arm64` cell makes emulating arm64 pointless. Both bind the
kernel's catalogue too. What they cost, measured 2026-11-23 over the eight reachable manifests: nothing, since
none writes `ci:` on a command. **Rejected: a cross product, and emulation in a platform cell.** Each reopens
when a product asks for that combination on one leaf.

si#861 added `ci: { gate: { paths, label, env } }` on an aggregate. **Diagnoses:** a gate that is not a mapping,
a key under it other than `paths`, `label` and `env`, a `paths:` that is not a non-empty list of non-empty
globs or a glob outside the `*`/`**` subset (`!`, `?`, `+`, `[...]` mean something in GitHub's filter syntax the
decide step does not implement, so the gate would never match), a `label:` that is not a non-empty string, an `env:` name that is no variable name or a value that is no
scalar (a float, which YAML would have rounded, or a non-string name is refused with "quote it") or carries a `${{` expression (secrets reach a job through the secrets module, si#833), a gate with
neither `paths:` nor `label:`, which no event could start, and on an aggregate any `ci:` key but `gate:`,
`cadence:` and `timeout_minutes:`. **Expression rule:** `gate:` on a leaf, which could have been rendered as a
gated job of one member; the way out is `depends_on: [<leaf>]`. It binds the kernel's catalogue too. What it
costs: zero: #860's 2026-11-23 measurement found no `ci:` on any command in the reachable manifests, and `gate:`
is new in #861. It reopens when a product asks to gate a single leaf without wrapping it.

si#874 added the top-level `merge: auto`. **Diagnoses:** a value other than `auto` (a bare `merge:` too), and,
once derived, a product with no CI workflow (nothing would gate the merge) or whose CI workflow has no
`workflow_dispatch` (the merge could not dispatch it on the base). Each names the way out; nothing it refuses
could have worked. **Not counted, by ruling:** the refusals of a hand-written trigger workflow read from its
file (no file, a file outside the root, not a workflow, no `name:`) are decided by a file on disk, like
`--check`'s foreign-file refusal. **Expression rule:** none; the policy is fixed, so there is no parameter to
refuse.

si#1389 added the top-level `handoffs: cache`. **Diagnoses:** any other value (a bare `handoffs:` too), and a job named
`handoff-cleanup` in a workflow whose files cross through the cache, since the kernel adds a job of that name and one of
the two would be lost. **Expression rule:** none.

Since `support github workflows` derives ci.yml for a product with no `workflows: ci:`, the derivation's own
refusals are reached from the manifest and counted, all of them diagnoses: a consumer whose producer the CI
does not run, a cycle through the leaves' artifacts, no leaf a machine may run, an `after_all` leaf that
produces for another, a report upload with no `suites: reports:`, and a leaf that has not ruled on
`unattended:`. An absent `workflows:` section is no longer refused: it is what switches the derivation on.
Since si#860 a declared `workflows:` key switches off only the derived workflow of that key, so with
`workflows: ci:` declared the cadence files are still derived, and a variant key (`python`, `platforms`,
`timeout_minutes`, `emulates`, `params`) on a leaf that would run in the product's own ci.yml is a further diagnosis:
nothing would read it.
So is a leaf with `python:` or `platforms:` that produces an artifact another leaf consumes: its cells would
produce it once each, and one run hands an artifact over once.
Since si#861 a gate's members leave the main and cadence runs for the gate's own file (since si#1167 a
scheduled aggregate's members theirs, under the same diagnoses), and these
are diagnoses too: a member that may not run with nobody watching, a member with `ci: skip:` (its membership
already keeps it out of the main job), a member with `cadence:`, `platforms:` or `python:` (the gate's file
decides when and where it runs), and an artifact handed between a gate member and a leaf of another file in
either direction, unless it has a `registry:`: artifacts do not cross workflow files.
Since si#993 an aggregate with a matrix axis (`ci: { platforms: }` or `ci: { python: }`) runs its members as the
steps of one matrix job, a cell per value, so each member sees the tree the members before it left in that cell.
Two axes on one aggregate are si#860's expression rule, as on a leaf. The diagnoses mirror the gate's:
`gate:` and an axis on one aggregate (no derived workflow runs a gated matrix, so one would shape nothing), a
member that may not run with nobody watching, a member with `ci: skip:`, a member with an axis, `cadence:` or `emulates:` (decision F1: the matrix job decides when and where it runs, and a macOS or Windows cell has no binfmt),
an aggregate whose members all run `after_all` (its job would run nothing), an artifact handed into the job or out
of it unless it has a `registry:` (each cell builds on its own tree, and one run hands an artifact over once), and
a matrix job whose file the product declares as its own (the key would shape nothing).
Since si#1018 `routes:` is the third axis on an aggregate and `env:` sits beside any axis as the matrix job's
literals, so the diagnosis that refused `env:` beside an axis is gone. One diagnosis is new in its place: under
`routes:`, a member whose own `ci: env:` sets `DELIVERY_ROUTE`, which wins over the cell's and would run that
member on one route in every cell.
Since si#1319 a publishing leaf in a matrix job is a diagnosis too, a member of the aggregate or a leaf with cells of
its own: the job's token only reads, so the push would fail in every cell. One that publishes with a secret of its own
(`env: pass:`) is let stand. A diagnosis too is a command that a release plans and that asks for more than one run, with
`platforms:`, `python:` or `routes:`, an aggregate or a leaf: the release runs its members in one job, so one of the
named cells would run and nothing would say so. So is an aggregate whose `runner:` would get no job.
Since si#1286 a release per platform is derived too, and brings two expression rules: beside a release aggregate that
names a release, or beside a second aggregate with `platforms:`, the cells are refused, because each would derive the
same release.yml. Measured over every reachable manifest: none declares `ci: platforms:` under `ci release`. The
diagnoses: `ci: cells:` with no cells to take files from, or naming one the release does not build; a member that is
not `unattended: true`, or whose command needs a version, which such a release never has; a declared job under a derived
job's name; a command of the product's own that is handed a token or a secret and does not say whether it publishes; a
published entry with no tag; a kernel command that takes one artifact from several cells; `platforms:` or `cells:` where the file is the product's own exception, or beside a `ci:` key nothing would
read. The others are `tag_from:`'s: it stands beside a `tag:`, or is not a file and a key; and, when the command reads the
file, it is absent, unreadable, without the key, with it twice, with it empty, or with quotes or a comment.
Since si#887 a leaf whose catalogue command cannot run without a parameter that neither `with:` nor
`ci: { params: }` binds is a diagnosis too, in the main, cadence and gate files alike.
Since si#862 the release job is derived by the same verb, through the workflow model, so its refusals are
reached and counted too; none is new, they were raised at rendering before, where no seam reaches. All are
diagnoses: an aggregate that passes no `tag` or passes anything else, a member that may not run with nobody
watching, and an `env: pass:` name starting with `GITHUB_`, which GitHub refuses to store as a secret. The
release plan resolves its aggregate's words against the command tree (`_leaves`), and those words come from
the tree, so they always resolve; the same walk reached from `website: by:` refuses a line that names no
group and command, or one the manifest does not declare.
A release aggregate's `ci:` holds `emulates`, `timeout_minutes` and `runner`, the emulation, time limit and
machine of the one job the derived release runs in, and `artifacts_timeout_minutes` and `native` for the jobs after it; any other key there is a diagnosis, since it would shape
nothing in that job.
The refusal to overwrite a file at a derived path that the kernel did not generate is not counted here:
it is decided by the file on disk, not by the manifest.

#722 (si#863) added one diagnosis and no expression rule: a release's `emulates:` whose job runs on a runner
kind that cannot register emulation (`self-hosted-container`, an LXC runner). The registration is refused there
with `permission denied`, so the job would fail in its first step; the message names both ways out.

si#833 added one diagnosis and no expression rule: a name under an environment's new `secret:` key that
is in neither its `required:` nor its `optional:`. The deployment never reads such a name, so there is no
value to keep out of the output. **Rejected: a name pattern** (`*_TOKEN`, `*_SECRET`) deciding what is
secret. Over the eight reachable manifests it missed three of the seven measured secrets (`VSCE_PAT` and
two `*_CLIENT_SECRET`) and hit a flag (`COCKPIT_REQUIRE_SECRET: "0"`), and a product could only change
the answer by renaming a variable. It reopens if every real secret comes to follow the readers' suffixes.

si#877 narrowed a refusal and added none: `required:`/`optional:` with no `stack:` is refused only on a
backend the kernel ships (`portainer`, `devcontainer`), which hands such values to a stack and nothing
else. It was counted as a diagnosis, and for a backend the product registers it was an expression rule: a
product backend is itself the deployment the values are given to, and agile-cockpit had to keep
`SECRET_KEY` in its own code, without the redaction, to get past it. Over the ten reachable manifests only
biz-cockpit declares such values, on two `portainer` environments that both have a `stack:`, and no
product registers a backend under a name the kernel ships.

si#820 added two diagnoses and no expression rule, on the carrier name and on the prefixes si#815 left
open. The name reached `inventory.ini`, a `bash -c` line in the Pulumi container and a path unquoted:
measured with the pinned images, Ansible read a name with a space and a `key=value` in it as a host with
that variable set, and the shell ran a `;` in it as a command. **Diagnosis:** a carrier the kernel makes
whose name Proxmox refuses as a hostname - the name is the container's hostname, so it could not be made,
and in the same measurement Pulumi and Ansible refused or misread only names Proxmox refuses too.
**Diagnosis:** a `runner: token_from:`, or a `portainer: url_from:` on a carrier the kernel makes, with
whitespace in it - the play's `lookup('env', ...)` splits its term and reads nothing, so the Portainer
play wrote an empty admin password behind a kernel check that had seen the variable set. A `-` in a prefix
is not refused; it reaches the play whole. **Rejected: an expression rule** that every carrier name be
lower-case letters, digits and `-`. It was built and struck before it shipped: Proxmox, Pulumi and Ansible
all take `Haus`, `HAUS` and `haus.lan`, and a Portainer somebody else built reaches none of them, so it
refused names that would have worked and bought one form, not safety. It reopens if a reader of the name
is found that refuses or misreads a name Proxmox accepts. Measured 2026-11-21 over the eight reachable
manifests, one declares a carrier, `hausportainer`, and the diagnosis does not refuse it.

si#815 added one diagnosis: a carrier's `runner: repository:` outside GitHub's own characters (an owner
is letters, digits and `-`, a name adds `.` and `_`) names no repository a runner could register on. It
came with a security finding - the runner's repository, labels, name and token prefix, and Portainer's
`url_from:`, reached the Ansible play as templates - and that is closed by writing every manifest value
into a vars file tagged `!unsafe`, not by a rule. So the labels, the carrier name and the prefixes take
any character they took before, and no expression rule was added for them.

si#809 added one of each, for a `directories:` path written as `${NAME}`. The diagnosis: a name that is in
neither `required:` nor `optional:`, which the deployment never sends, so the path could never resolve.
The expression rule: any other template shape - `$NAME`, `${NAME:-default}`, or text around the variable
outside the path set. A default would have worked, and is refused because a missing value would put the
directory where nobody declared it; every form it refuses was already refused by the path set before
si#809. What the path resolves to is decided at run time, by `deploy up`, on the resolved string.

si#492 left the diagnosis count where it was, by two moves. `launcher: env: pass:` became a command's own
`env: { pass: [...] }`, so the seven checks on the top-level section became five on the command's key plus
one that refuses a leftover `launcher:` section by name, with the way out. And an `env:` written on an
aggregate is refused, because an aggregate runs no `toolchain:run` line and the names would reach nothing;
the message points at the member commands. All seven are diagnosis, as the seven before them were.

si#580 added one diagnosis: a `depends_on` entry may now name a command by its group path, as the CLI
types it (`build toolchain`), and one whose group or member does not exist is refused with what the group
does hold. It refuses nothing that loaded before: an entry with a space in it was "not a command in the
manifest" until then. A bare name several groups own is still refused, as diagnosis, and its message now
names the qualified spellings out.

si#590 added one diagnosis: a key the `claude:` section, or one of its marketplace entries, does not
read. It was ignored before, so `auto_instal: false` left the automatic install on and `rev:` left a
marketplace unpinned, and neither said so. The message names the keys the section takes. Over the nine
reachable manifests it refuses none.

si#781 added six diagnoses and one expression rule, all on a carrier's new `runner:` half. A runner
with no `repository:` or no `token_from:` registers nowhere, a repository written as a URL registers at
`https://github.com/https://...`, a label that is not a string is no label, and a `runner:` on a carrier
with no `proxmox:` states a runner no command could install. The expression rule is a bare owner:
`config.sh` would register an organisation runner with it, so the refused manifest would have worked. It
stands because organisation registration is unmeasured and was not asked for; every runner this account
has is registered on a repository (#338). No reachable manifest declares a `runner:`, so it refuses none.

si#489 added two diagnoses and one expression rule, all on a release aggregate. With
`release:github-publish` in its plan, the **published release** is the public statement, not the tag. So
the tag may be pushed before the image, every publish comes before the GitHub publish, and so does the
tag, which the publish needs on origin. A publish after it would announce a push that has not happened, and
a tag after it is a release that never publishes: both are diagnoses. The expression rule is that **the
aggregate makes its bundle**: no member may produce the artifact the aggregate names as its `release:`. Such a
plan would run, and only the model export broke on it. Measured first, it reaches nothing: of the eight
reachable manifests only simplon's declares a release aggregate, and no member produces its bundle.

si#487 added one expression rule: a release aggregate plans `release:check` first. A dispatch release
without it would run, unchecked, so a product loses a way to say something that worked. Measured first, it
reached only simplon's own manifest, the one reachable manifest that then declared the dispatch flow, and
simplon adopted the check in the same change. It binds the kernel's release as it binds a product's. It used to
hold only the aggregate a `workflows: <key>: release:` named; since si#862 that key is retired and every
ReleaseTask derives release.yml by itself, so the rule holds every one. Re-measured over the reachable
manifests before the change: simplon's and firn's declare one, and both start with the check.

si#862 derives release.yml from the ReleaseTask, and added one expression rule: **two release aggregates are
refused**, because each would derive release.yml. Both used to load and run from a terminal. Measured first,
no reachable manifest declares two; it reopens when a product needs two dispatch releases. It binds the
kernel's own `ci release all` with the product's. The two si#490 expression rules beside the release, a second
`on:` and its own `concurrency:`, moved with the release to the ReleaseTask and are unchanged. **Diagnoses:**
the retired `workflows:` keys `release:`, `emulates:` and `timeout_minutes:`, and a workflow-level machine
beside the release, each named with its new place on the ReleaseTask's `ci:`, since nothing reads them any
more; a ReleaseTask `ci:` key where `workflows: release:` declines the file (then `handwritten:`, since si#864 an
`exception:` without jobs), which would shape nothing; a
`workflows: release:` with no `jobs:` and no ReleaseTask, a workflow with no job.
Its `website: { pages: release, by: }` switch, which derives the `docs` and `pages` jobs, added diagnoses only:
a `pages:` value other than `release` (cleon's per-push deploy is the trigger that would add a second), `pages:`
without `by:` or `by:` without `pages:`, a `by:` that is not `<group> <name>`, the switch where no release.yml is
derived, a `by:` command with a leaf that may not run with nobody watching or with no `build:site` leaf in its
plan, a declared release job named `docs` or `pages`, an `after:` that is no list of job keys or names a job
not declared beside the release, and a `website:` that is no mapping.
si#862 had the derived ci.yml keep each `path:` artifact release.yml consumes for a later release to promote,
and added two diagnoses with it: such an artifact that ci.yml also hands from its main job to a cell job, and
one named like the report upload, because upload-artifact refuses a second artifact of one name in a run and the
keeping upload would have been red on every push run. #789 removed both, with the upload. The release now
builds what it consumes in its own run (the `artifacts` job), so no run is read by another and nothing in ci.yml
is kept for it: the two names cannot collide, and a refusal for a collision that cannot happen would be a rule
with no cause. Two diagnoses went and no expression rule moved; the table above is the census.

si#936 added four to `layout:` (428 to 432). A `projects:`, `project_tests:` or `outputs:` that is not a mapping is a
diagnosis, it declares nothing. **Expression rules:** a map key that is not `<technology>/<project>` and a
`template:` that is not the int 1, plus a project name that is empty, blank, `.`, `..` or a path (diagnosis, the
shared helper). The two expression rules would load, and the value would simply never be read as meant. Nothing
there refuses a tree, only a value that cannot be read (no product manifest declared the keys when they were added, measured 2026-12-02; simplon declares them now).
si#1366 makes two of them narrower and adds none: a project name may be nested (`java/shop/orders`), and the list of
technology names is a closed one, from the firn package `simplon.layout`.
si#1482 refuses a tree after all, at run time and so outside the census: `test:layout` is red for a file that is neither
where the template puts it nor declared. It is an **expression rule**, because such a tree works. It was decided by the
maintainer on 2027-01-01 and measured the day after over 14 repositories: 12 had such a file. What it costs a product is one line
for a folder, which the message writes out; for all 12 those lines made the check green.

si#467 added seven diagnoses and no expression rule. They come with `launcher: env: pass:`, the names
forwarded by name into the kernel's container. A section, `env:` or `pass:` of the wrong shape, and an
unknown key under either, would forward nothing, so the command that needed the variable would fail on the
container route. A name that is not an environment variable name cannot be written into the launcher's
list. A name the launcher sets on that container itself (`HOME`, `PYTHONPATH`, `LAUNCH_*`, ...) would break
it. A name the launcher already forwards is accepted. `layout:`'s unknown-key refusal is billed as an
expression rule because the product it refuses still works. These two are not, because it does not.

si#343 added one expression rule and one diagnosis. The rule refuses a `consumes:` on a `build:image`
command. Its `file` port is bound by the `contexts:` of the image it builds, which already names the files,
so `consumes:` would say it twice - the same reason si#435 gave. Nothing it refuses was accepted before,
because the port is new, and none of the eight manifests declares a `kind: file`. The diagnosis is a `file`
context with no `path:`: the build is handed the directory the file lies in, so there is nothing to hand.

si#435 added one expression rule: a `consumes:` on a `deploy:up` command. Its port is bound by `deploy:
source:`, which already names what is deployed, so `consumes:` would say it twice. Nothing it refuses was
accepted before, because until si#435 the command had no port to bind, and none of the eight manifests writes
it. It moved one diagnosis earlier without adding one: a `deploy: source:` naming an entry `artifacts:` does
not declare is refused at load by the port's rule, not first when `deploy up` runs.

si#419 added one diagnosis: a `parallel: true` aggregate may not run a consumer beside the producer of
what it consumes, because a fan starts its branches at once and the consumer may read the artifact before
it is written. No live manifest says `parallel:`, so it refuses none of them.

si#583 added one diagnosis: `claude: { auto_install: }` that is not `true` or `false`. A quoted
`"false"` is a truthy string, so read loosely it would have installed what the product said not to.

si#578 added one diagnosis: a pinned `with:` value whose type contradicts the scalar annotation of the
body's parameter, such as an unquoted `bootstrap: true` for a `str`. Nothing converts a `with:` value, so
it reached the body as a bool and failed there as a traceback. The same check runs when the CLI is
assembled and when a gate runs a command, so one manifest line gets one answer. Over the nine reachable
manifests it refuses none of the pins whose body imports here. si#1347 widened it to a value that is no list
where the body takes one, which was read letter by letter; it too refuses no pin of a reachable manifest.

si#433 added one diagnosis: `passes:` on a leaf. A leaf plans no other command, so it has nothing to
pass a value to. Whether a leaf takes what its aggregate passes is a question about the leaf's body, so it
is asked when the CLI is assembled and is not counted here.

si#420 added one diagnosis: two ports of a product command that hand one `param:` two different artifacts.
The body receives one name, so one of the bindings was dropped without a word.

si#396 added two diagnoses: `claude.requires:` must be a list of executable names. Whether a named
executable is on PATH is asked of the machine, so it refuses at run time and is not counted here.

si#344 deleted the `env_groups:` key and took its rule (si#43) with it - everything under `cd:` takes an
environment and nothing under `ci:` does, so there is no second spelling left to contradict. It added two:
a product may not declare `transparent:` on a group, and nothing under `ci:` may declare `env_first:`.
One deleted, two added: the expression-rule count went up by one, from 28 to 29, not down.

si#719 struck an expression rule: a `permissions:` beside `release:` that set `contents` or `packages`
below `write` was refused, because the workflow-level block was where the release got its write scopes,
so every other job inherited them. The derived release job now carries those scopes in its own block, a
lower workflow default takes nothing from it, and the rule had nothing left to guard. si#720 added two
diagnoses for `timeout_minutes:` beside `release:`; si#862 retired that key, and they went with it.

A **load-time refusal** is one raised on the way from the manifest to a decision, with no tool consulted
in between. Refusals that happen later - a command whose tool is missing, a build the daemon rejected - are a
different population with a different cost, and are not counted here.

{{< callout type="info" >}}
**None of these three numbers is typed.** They are computed by walking out from the two places a manifest
enters the kernel - `manifest.load(text)` and `ProductContext.manifest_data()` - and from where a workflow
or a task module is rendered from it (`workflowgen.render`, `taskgen.render`) or a value it left unread on a
field is read, and compared with this table by `tests/test_refusal_census.py`, which is also what makes a new
refusal impossible to add quietly: an unclassified one has no census entry, and the suite goes red naming it until somebody says which kind
it is. A number typed onto a page is wrong on the first day nobody checks it, and this repository has
proved that twice.
{{< /callout >}}

**The total nearly doubled without a single new rule being written, and that is the most useful thing on
this page.** The census began as a list of modules, and a list is right only for as long as somebody
remembers it. It was first found short by one module - the `suites:` section is refused in the command module
that reads it, sixteen refusals outside a census whose entire purpose is that the sum cannot grow quietly.
The repair at the time was to add that module to the list. The list was then found short by six more.

So the population is no longer listed. It is derived from the two seams above and everything the kernel
reaches from them, and the derivation agrees three separate times with a number somebody had measured by
hand - the loader's two modules exactly, and the `suites:` sixteen exactly. What it added, on the day it
landed, was six modules: the ones that refuse a product's `nexus:`, `claude:`, `images:`, `site:` and
`workflows:` sections, plus the image pin - and the sentence this section used to carry named that pin as
its example of a refusal that is *not* load-time. It is decided on a string in the manifest with nothing
running.

Most of what came in is diagnosis; the few that cost a product something hold the kernel to them as well,
and the table below carries the live split rather than a sentence about it. The lesson is not about any
one of them: **a count that is computed rather than typed is still only a count of what you pointed it
at**, and the fix for that is to stop pointing it by hand.

### How far an expression rule reaches

Self-binding is not a third bucket of refusals; it is how far an expression rule reaches. Split that way:

| reach | count | meaning |
| --- | --- | --- |
| the kernel is held to it too | 96 | the same check rules on the catalogue's own declarations - over the merged tree, or over a product-owned section the kernel would go through unchanged |
| a statement about the platform/product seam | 15 | the rule *is* the asymmetry - the platform owns which groups exist, and "the kernel too" means nothing |
| the kernel exempts itself | 0 | there is no longer a rule the kernel declines to apply to itself |

**That last row used to say one, and how it got to zero is the point of measuring it.** The rule was
`check_every_task_is_used`: a product could not declare a command no task instantiated, while the kernel's
own catalogue does exactly that - its `commands:` is an **offer**, because a command needing product data must
not become a baseline task that dies on its first line. It was the only one of the expression rules with
no measured cause in ticket, commit or docstring, and across every reachable manifest - this kernel's own
and the five products that install it - it had refused nothing, ever. So it was struck.

**A number that used to stand here has been withdrawn, and withdrawing it is worth more than it was.** The
exemption was also published with a *size* - the rule would have refused *14 of the kernel's own 22*
catalogue commands - and that number was quoted here, in the working agreements, and in the commit that struck
the rule. It does not survive reading the rule's signature: `check_every_task_is_used(flat, product_tasks)`
was called with the merged tree and the **product's** `commands:` block, and the catalogue's coordinates were
never handed to it at all. The count was right and the set was wrong. That has now happened four times in
this repository, every time to a number that was correctly computed, so the lesson is worth stating as a
rule of its own: **a number about a set is two questions, not one.** Is the count right, and is it the set
being talked about? The second one is the one that keeps going missing.

**What replaces it is a measurement rather than a label.** The reach column above was hand-written, and a
hand-written word beside a rule is exactly the kind of thing that was wrong. So the kernel's own manifest is
now loaded against the real catalogue with every rule-bearing function on the merge path recorded, and each
rule is asked what it was actually handed. The catalogue holds **129** coordinates and its own tree places
**24** of them; those 24 are the platform's half - in the merged tree because the catalogue put them there,
not because this product asked - and all 24 reach every rule the table calls *held to it too*. Exactly two
functions never see them, `check_no_old_form` (which rules on the product's document alone; it was shown
the catalogue until si#85, for the rewrite it no longer prints) and the one that enforces which groups
exist, and every rule in both is a seam statement. A rule labelled *held to it too* that was handed only the product's
half is now red - which is the shape the struck rule had, and nothing would have caught it.

The row stays, at zero, and the suite goes red if it ever leaves zero without an argument. A
self-exemption is not automatically wrong; an unexamined one is - and neither is a *measured* one, if the
measurement was taken over a set the rule never saw.

**Striking it cost something, and the price was paid rather than argued away.** A product that moves a
task onto a catalogue coordinate and leaves its own `commands:` entry standing beside the new placement
loses that body *silently*: the manifest loads, the catalogue's body runs under the name, and the half
still being maintained is reachable from nowhere. That was pinned as a characterisation - a test that
records the silence - and it is now a **diagnosis** instead, one that names only the case the old rule
was actually catching: a declared command whose name a task has already taken for a different body. A
declared command nobody names at all is still an offer and still loads, which is the difference between the
two rules and the reason the second one is not the first one under a new name. Measured over all six
reachable manifests before it was built: **zero** would be refused by either.

### Before you add the next one

An expression rule has to answer three questions before it is built - in the ticket, not afterwards.

- **Does it forbid something a product might legitimately want?** If so, which product, and what does it
  do instead? The bar is *zero violations across the existing manifests*, measured rather than assumed.
- **Is it diagnosis or expression rule?** Diagnosis needs no such justification. Most refusals are
  diagnosis, which is why the total is much less alarming than it looks.
- **Would deleting be cheaper than guarding?** A second source you do not have cannot drift, and it needs
  no rule to watch it.

The census, the three questions and the reasoning behind them are [#48](https://github.com/marcozwyssig/simplon/issues/48).

**The third question, answered by deleting** ([#1059](https://github.com/marcozwyssig/simplon/issues/1059)).
`generate:` was a hand-kept list of the groups a product's CLI module registers. A kernel bump moved two
commands into a new subgroup the list did not name, the module dropped them, and the drift gate agreed with
the list it was rendered from. The first fix was a guard: refuse a group the list leaves out. Review found
it locked a renderable subgroup out behind a migrating parent and still dropped a group whose body did not
import. What replaced it is derivation: `support tasks generate` registers every group holding commands,
minus the ones held back, and a group added by the catalogue is in it with no manifest edit. One thing
holds a group back: a body whose sole blocker is a default with no literal form (the migration state the list
was made for). An aggregate that `passes:` a value, and a leaf that plans, held a group back too until
[#1155](https://github.com/marcozwyssig/simplon/issues/1155) rendered them; the module's dispatcher then takes
a `leaf_args` keyword, and a dispatcher without one is refused at `register`. Such a body holds back its
whole top-level tree (`support` with everything under it) and nothing beside it, because a tree split
between the generated module and the reflective assembly loses a parent or registers one twice. Each
held-back group is named with its reason on every run. Every other reason a command cannot be rendered
refuses, naming the command and the cause.

**A list still written is accepted and not read.** The run warns that it is unread (the wording is in
`simplon.tasks.taskverbs.generate`), and a list naming a group the manifest does not declare is still
refused at load, as before. Retiring the key with a load diagnosis reopens once no reachable manifest carries
`generate:` - which manifests still do is measured over the reachable set at that time, not recorded here.
The guard stays rejected until a product needs a group left out deliberately while it renders.

---

## A missing tool is not a failed tool

> A tool that is missing is not the same as a tool that failed.

A step that shells out has **three** outcomes, not two: the tool is not installed, the tool ran and
failed, the tool ran and worked. A step that collapses the first two into one has an answer that is
wrong half the time.

So: a step whose tool is not installed reports a **hint** and exits zero. A step whose tool is installed
and *fails* is loud - an error on stderr and a non-zero exit code.

**The shape that gets this wrong.** A function that returns `None` on any non-success and logs a
warning, wrapped by a command that returns zero either way. Read it and it looks careful. Run it, and a
run in which the tool died is byte-for-byte indistinguishable from a run in which it succeeded: exit code
0, no exception, the raw inputs still sitting there, and none of the output the step exists to produce. A
warning is the only trace, and anyone measuring the run by its exit code - which is every CI system -
learns nothing.

**Why a branch like that survives review and a full suite.** It is reached only by the callers who lack
the local tool: every caller with the binary installed takes the other branch and never enters it at all.
A branch that only some arrangements reach is untested in practice however green the suite is, and
"nobody has complained" is evidence about your callers, not about your code.

The rule keeps the original promise and adds the distinction it was missing:

- no tool at all → hint, exit 0. Not every machine that runs the loop is the one that archives, and
  archiving must not itself be the reason a run is red;
- a tool that ran and failed → `log.error` on stderr, non-zero exit code;
- the function still **never raises**. It returns an outcome object with two predicates - `ok` and
  `failed` - so a caller that ignores it is unaffected and a caller that cares can tell the two cases
  apart. An exception was considered and rejected: it would reach direct callers as an unhandled
  traceback, which is loud in the wrong way and in a place the caller cannot decide about.

The rule now shapes every kernel command that shells out. `build:site` is the clearest case: no Docker on the
host is a hint and exit 0, because the machine that runs the loop is not always the one that publishes
the website; Docker present and no site produced is red. And note what that second case has to include -
a site generator exits 0 on an empty content tree, or on a `contentDir` pointing at nothing, so the command
wipes the destination before building and then checks that a home page exists afterwards. **A build that
produces nothing is not a green build, whatever the tool's exit code says.**

{{< callout type="info" >}}
**Check your own:** find every place you call an external binary and ask what distinguishes "not
installed" from "installed, exited 3". If the only difference in your code is the wording of a log line,
they are the same case to every caller you have, and one of them is wrong.
{{< /callout >}}

---

## A container that writes into a mount runs as `--user`

Any container that writes into a bind-mounted host directory is passed `--user uid:gid`. Not caution -
a mechanism, and it bites from both directions.

A bind mount hands the container the host's inodes. Whatever uid the image happens to run as is the uid
that ends up owning the output, and neither of the two possibilities is safe.

**Direction one: the image runs as a non-root uid that is not the caller's.** It cannot create anything
in the mounted directory at all. An image whose default user is uid 1000, run against a host account with
some other uid, mounting the host's report directory at `/work`, dies on its first write:

```text
java.nio.file.AccessDeniedException: /work/allure-report
```

The same run with `--user "$(id -u):$(id -g)"` succeeds and produces the archive. Which means the branch
is broken on every machine whose uid is not the image's - that is, on every account that is not the first
one created on its own system, and on most CI runners.

**Direction two: the image runs as root.** Not obvious from the first, and worse, because it *succeeds*.
The run writes its output owned by `0:0`; the caller's own `rm -rf build` then comes back:

```text
rm: cannot remove 'build/website/index.html': Permission denied
```

and a root-owned lock file is left behind in the **source** tree - enough that the *next* run fails with
`failed to acquire a build lock` even when that run passes `--user` correctly. One run without the flag
poisons the working tree for every run after it.

The reason `rm -rf` failed is worth stating precisely, because it is not about who owns the files:
unlinking an entry needs write permission on the **directory** that holds it, and the container created
those directories.

The rule lives in exactly one place, `docker.user_args()`, with both measurements in its docstring. It
started as a private helper beside one caller and moved the moment a second command needed the same argument
for the same reason - because a convention restated in two modules is a convention that will drift in one
of them. On a host with no uid concept it returns an empty list: there is no ownership on the mount to
get wrong.

{{< callout type="info" >}}
**Check your own:** for every image you bind-mount into, run `docker run --rm --entrypoint id <image>`.
`uid=0` is direction two and will leave you files you cannot delete; any other uid that is not yours is
direction one and will fail to write at all. Both are fixed by the same flag.
{{< /callout >}}

---

## The catalogue travels inside the package

The command catalogue ships **inside** the kernel's Python package, as package data, rather than sitting in
the repository and being found by walking up the tree.

A package that resolves a data file of its own by counting directory levels to a repository root has
bound itself to one arrangement. `parents[5]` - five levels up - is exactly correct while the package is
vendored inside that repository, and meaningless once it is installed: from `site-packages`, five levels
up is somewhere else entirely, the file is not there, and the read raises `FileNotFoundError`. The
package cannot read its own catalogue.

The interesting part is not the mistake, it is why a full suite says nothing about it. Every test reached
the code through a `sys.path` adjustment against the source tree - which is the normal, sensible way to
test a package you are developing. So every test ran in the arrangement where the path is right, and the
one arrangement in which the defect exists is the one arrangement nothing exercised. There is no amount
of coverage that fixes this, because the uncovered thing is not a line.

The fix moved the file next to the code that reads it, declared it as package data, and added the test
that had been missing: the only test in the repository that builds the wheel, installs it, and uses the
package the way a consumer does.

**The rule underneath it:** *a tool never used in its own house rots unseen.* It is why the kernel is a
product of itself - its own manifest declares its own build, test and support commands, assembled
by the very kernel that repository builds. When a commit breaks the assembly, it fails in the same round
rather than after a release.

{{< callout type="info" >}}
**Check your own:** `pip install` your wheel into an empty virtual environment, `cd` somewhere that is not
your checkout, and import it. Anything that resolves a path relative to `__file__` and then walks *up*
is a candidate; anything that walks up past the package directory is the defect.
{{< /callout >}}

---

## A group with no commands does not appear

Two questions that look like one, answered differently, and the difference is who made the promise.

- A group the **product's own tree** names and leaves empty is a **load error**, naming the group.
- A group only the **catalogue** offers, that the product's tree never mentions, is **silently dropped**
  from the assembled CLI.

What that prevents is a `--help` listing a sub-application for every platform group the product never
filled. `release` and `monitor` render as bare placeholders, a user reading the help sees two
capabilities the product does not have, and finds out by running one. The help text is the contract; a
menu entry that leads nowhere breaks it as surely as a wrong answer does.

Both halves are needed and neither alone is right. Dropping every empty group would swallow a real
mistake - a product that declares a group and forgets to put anything in it has announced something it
does not have. Erroring on every empty group would refuse to load any product that has not yet filled all
six of the platform's slots, which is every product on its first day.

Two details, both of which are easy to get wrong:

**Where the decision is made.** In `load()`, not in the merge. The merge only ever sees the new-form half
of a manifest that is still migrating, so pruning inside it drops a group that was filled through the
*old* form - which, from the merge's narrow view, looks identical to a group nobody filled at all. A
decision has to be made where all the information is, and the merge is not that place.

**What counts as empty.** The whole *subtree*, not the one path. A parent group can hold no direct
command of its own while a child group underneath it holds four; measured per path, the parent looks
empty, gets dropped, and its children have nowhere left to hang from.

The check is made against the **assembled application** rather than against the parsed manifest, because
the parsed manifest is not what a user types against: a group that was correctly dropped shows up as an
unregistered command, and everything the product does implement still works.

A second defect of the same shape sat next to it. A flat-form manifest could declare `import:`, make
catalogue coordinates available, reference none of them, and load perfectly clean having placed nothing at
all - no command, no warning, no error. That one is gone at the root: `import:` no longer exists, and a
manifest that still carries it is refused by name. **A mechanism that accepts something and does nothing
is the shape of both**, and it is worth looking for by name.

{{< callout type="info" >}}
**Check your own:** run your CLI's top-level `--help` and try every group it lists. Any entry that exists
in the listing and has nothing behind it is this defect, and it is the cheapest of the six to find.
{{< /callout >}}

---

## A name collision breaks loudly

When a catalogue-placed command and a product's own command land on the same name with *different*
bodies, the loader stops and names both bodies. It does not pick one.

The mechanism that makes this dangerous is a two-line merge: `{**inherited, **spec}`, the later
declaration winning. Nothing about that is unusual, and it is right for every key except the one that
names the body. When the two dictionaries name **different** bodies, the command still resolves, the help
text still reads plausibly, and the only proof of which body actually ran is what the host looks like
afterwards.

That is the failure mode worth naming: not an error, not a warning, not even a wrong answer - a
*plausible* answer, with the evidence for it outside the program.

The rejection names both bodies by their real `module:function` rather than only the coordinate they
share:

> task 'support install' redeclares `command:` from 'support:install' to 'install' - two different bodies
> placed under one name: the platform's is `simplon.tasks.hosttools:install`, the product's is
> `orchestrator.cli:install`. Which one runs is exactly the silent choice this loader refuses to make [...]

`install` and `install` read identically; `simplon.tasks.hosttools:install` and `orchestrator.cli:install`
do not. A human cannot act on the first pair and can act on the second, which is the entire job of the
message.

Refinement stays silent, because it is not a collision: pointing at the *same* command and changing the
help, the parameters or the pinned values is a product adjusting the platform's command, which is the
mechanism working. Deliberate replacement is available and has to be *said* - `override: true`, next to
the `command:` line - and an overriding node then stands alone rather than merging with the base's `help:`
and `params:`, because those describe the body that no longer runs.

This rule also decided where the command reference on this site comes from. The catalogue states the
**intent**; the assembled application is the **result**; between them lies this merge. A reference
generated from the catalogue would have described *both* colliding commands and said nothing about the
fact that only one of them runs. So the reference is read off the running application instead - and it
fails outright if the application does not assemble, which is a failure in the right place.

{{< callout type="info" >}}
**Check your own:** for any name that two configuration sources can both define, ask what the program
prints when they disagree. If the answer is "nothing, and then you look at the machine", the disagreement
is being resolved outside the program and you cannot review it.
{{< /callout >}}

---

## A step runs `sys.executable`, not `python`

A planned step is spawned with the interpreter that is currently running, by absolute path. Not
`python`, not `python3`, and - where it can be avoided - not the product's shell launcher either.

Two problems, one fix.

**`python` is whatever `PATH` says.** A step that starts through `python` rather than `sys.executable`
runs under a different interpreter than its parent process the moment `PATH` does not point at the same
virtual environment - which is the normal state on a machine with a system Python, a shell that was
opened before the environment existed, or a `PATH` a CI image sets for its own reasons. That does not
fail where it happens. It surfaces three steps later as a missing dependency, in a step that has nothing
to do with the cause, and the traceback names the innocent step.

**A shell launcher is a bootstrap being asked to do something it is not for.** The launcher's job is to
create the environment, install the requirements and exec the module. By the time a plan is running all
of that has already happened and the process *is* that environment's Python - so spawning each step
through the launcher repeats the whole bootstrap once per step, and forces the code to know which of
`myctl.sh` and `myctl.cmd` the current host can execute.

That second half is what made it worth a change rather than a note, because it is not a performance
argument. A POSIX launcher hard-coded into a step factory is not a slow choice on Windows, it is a file
the host cannot execute at all:

```text
WinError 193: %1 is not a valid Win32 application
```

and it fails on the first run that ever reaches that factory on that platform - which may be long after
the line was written, in a place nobody associates with it. The workaround is a per-platform ternary at
every call site, restated wherever a step is spawned, with the usual consequence for a convention stated
twice. With the interpreter already running, there is nothing to choose and nothing to restate.

One thing deliberately did **not** change: the identity stamp each step carries. It is what lets the
kernel verify that step *i* really is the step for plan leaf *i*, and losing it takes the plan tree with
it, and every subtree's `stop_on_failure` with that - so a gate chain would run on after a failure.
**Changing how a step is spawned must not change what it is.**

The launcher-based factory is still there, unchanged, for a product whose steps genuinely must redo the
bootstrap - a self-updating launcher, a requirements change mid-plan. That shape is rare, not wrong.

{{< callout type="info" >}}
**Check your own:** `grep` for `"python"` and `"python3"` as the first element of anything you spawn, and
for a hard-coded `.sh` or `.cmd`. Then print `sys.executable` in a parent and in a child and compare them.
If they differ, everything downstream is running somewhere you did not choose.
{{< /callout >}}

---

## What these have in common

Read them together and the same failure keeps appearing under different names.

**Four of the six are silence, not error.** A render that failed and reported success. A container that
wrote files nobody could delete. A package that could not find its own data in the one arrangement
nothing tested. A collision that resolved to a plausible answer with the evidence outside the program.
None of them threw. All of them looked fine.

So the working rule the kernel keeps applying is: **a mechanism that accepts something and does nothing
is a defect, even when nothing is on fire.** A section with no meaning left, like `import:`. An empty
group in a menu. A `with:`
that names a parameter the body does not take. A command key that is read by nobody. A gate whose hook
returns nothing. Each of those is now a load error or a warning, because a declaration that renders
nowhere is worse than one that fails.

And underneath that, the thing they actually share: **every one of the six lives in a branch that only
some arrangements reach.** A host without the local binary. An image whose default user happens not to be
yours. A package installed rather than vendored. A platform the code has never run on. A merge that only
happens when two declarations collide.

That is why none of them was found by reading the diff, and why none of them *could* be: in the
arrangement you are reading in, the code is correct. A test suite that always runs in one arrangement is
evidence about that arrangement, and a review is evidence about the reviewer's. The only thing that finds
these is putting the code in the other arrangement on purpose - which is a thing you can schedule, and is
cheaper than the alternative every time.
