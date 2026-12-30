---
title: "How"
weight: 3
cascade:
  type: "docs"
---

How you work with it: getting a command line into existence, the two words the whole model rests on,
the file that declares it, where a command body lives, what you see while it runs, and how a version
goes out.

This section is wider than installation on purpose. A chapter that explains how the loader reads your
manifest is not a reference entry, and calling it one would be a lie about what the page does - so
everything that EXPLAINS is here, and [With what](../with-what/) keeps only what you look a value up in.

{{< cards >}}
  {{< card link="getting-started/" title="Getting started" subtitle="Four commands from an empty repository to a working delivery CLI." >}}
  {{< card link="what-init-wrote/" title="What `init` wrote" subtitle="The rest of the scaffold: the product name rules, the ignore block, the starter manifest line by line, and shell completion." >}}
  {{< card link="task-and-command/" title="Command and task" subtitle="A template and a placement of it. Which keys belong to which, and the five things the loader refuses." >}}
  {{< card link="manifest/" title="The manifest" subtitle="The command tree, the group lock, pinning with `with:`, aggregates and the product data sections." >}}
  {{< card link="tasks/" title="Writing a command" subtitle="A body is a plain function. Where it goes, what it may assume, and how it reaches product data." >}}
  {{< card link="running/" title="Running a command" subtitle="What you see while a command runs, where its output is kept, and how to ask for the plain version." >}}
  {{< card link="ci-hosts/" title="Preparing a CI host" subtitle="What a self-hosted runner needs before a workflow points at it: the two privileges, the docker disk, and the sweep that warns before a build dies of a full one." >}}
  {{< card link="releasing/" title="Cutting a release" subtitle="One command. Why the tag *is* the version, why it pushes one tag and not all of them, what the guard refuses - and why a push to `main` publishes nothing." >}}
  {{< card link="library/" title="Deploying without the repository" subtitle="A product's deployment as a published library: an estate needs two files and docker." >}}
{{< /cards >}}
