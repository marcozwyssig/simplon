# Documents: one image, one section, one verdict (si#1499)

Decided by the maintainer on 2027-01-02. The reason now: cleon-firn writes a `[d2]` diagram into the arc42 documents, and every
product that renders one needs D2.

## Goals

- `build:documents` and `test:asciidoc` run in one image, which holds docToolchain and D2 in pinned versions.
- A product says what its documents are, in a section `documents:`, and nothing about docToolchain.
- A diagram that is not rendered is red in both commands, with document and line.

Not a goal: another output than HTML and PDF, and a choice of the docToolchain version per product.

## The image

`ghcr.io/marcozwyssig/simplon-documents:3.5.0-d2-0.12.2`, for amd64 and arm64. Its tag names what is in it. It is published by
hand, by a workflow of its own, only when one of the two versions moves; the kernel names it by digest in `adapters/pins.py`.

docToolchain publishes for amd64 only. What it adds is Java and Ruby gems, the same on each platform, so the image copies
`/home/dtcuser` from the original, by digest, onto Temurin 17 on Ubuntu and adds Graphviz and D2 (by checksum).

| Measured | Result |
| --- | --- |
| build, both platforms | about a minute, about 850 MB |
| HTML and PDF with a PlantUML and a D2 block, amd64 | 53 s, both pictures there, looked at, as SVG and as PNG |
| the same under emulated arm64 | 5 min 52 s, HTML and PDF written |
| the same on Alpine, arm64 | Gradle's `libnative-platform-file-events.so` crashes the JVM (SIGSEGV), so Ubuntu |
| a D2 block with a mistake | `SEVERE: a.adoc: line 16: Failed to generate image`, and rc 0 |
| the script of `test:asciidoc` in the JRuby of this image | runs, Asciidoctor 2.0.23, 18 s |

## The section

```yaml
documents:
  source: src/adoc                  # the default
  files:
    arc42/arc42.adoc: {}            # html and pdf
    guide/de/guide.adoc: {formats: [pdf]}
```

The kernel writes docToolchain's configuration below the output root on each run. `failOnMissingImages` is on. A
`docToolchainConfig.groovy` at the product root, the key `doctoolchain_version:` and `image:` at `test:asciidoc` are each
refused by the command that read them, and the message says what to write instead.

`test:asciidoc` checks its `documents:` patterns as before; without them, the `files:` of the section, and without a section
`**/*.adoc`.

A PDF theme is the document's own: `:pdf-theme:` and `:pdf-themesdir:` in its header (measured). docToolchain reads a
`pdfThemeDir` from its configuration and uses it nowhere, so the section has no key for it.

## Approaches not taken

- Mounting D2 into docToolchain's own image: no arm64 image to mount it into.
- A configuration file of the product's that wins where there is one: two ways to say one thing. Reopens when two products need
  a docToolchain setting the section does not have.
- The image with every release: 850 MB each time, and the digest in the kernel trails by a release.
