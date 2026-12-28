---
title: "Derived and hand-written workflows"
weight: 9
---

Which GitHub workflows the kernel derives in each product, and which ones a product still writes, and why.
Nothing on this page is typed: the table is read from `src/site/data/workflow-census.json`, which the
kernel task `docs:workflows-census` (si#1022) writes from the GitHub API. It runs every night, and a table that changed comes in through a pull request
([how](../../how/manifest/#a-change-that-comes-in-through-a-pull-request)). The date below is the day the table last changed.

**The population is computed.** A product is every repository of the owner that carries a root
`<stem>.sh`, the launcher, beside its manifest: a root `<stem>.yaml`, or a firn model below `src/firn/delivery/`
(si#1346). A launcher without either, or a model without a launcher, is named below the table. A repository that holds an estate, so says where something runs and builds nothing, is counted below
the table and not named. A run that cannot
read every one of them writes nothing, so this page shows the last complete measurement, never a short one.
It reads with the owner's own token, or with a GitHub App token minted for the owner (`token: app` with
`owner:`, si#1026); which of the two it holds is asked of GitHub, and an App installed on selected
repositories only is red, because the private ones outside it cannot be seen.

Each workflow file, and each entry of the product's `workflows:` section, is one of:

- **derived**: the kernel's `# GENERATED from` file that no `workflows:` entry declares, built from the
  command tree (`ci.yml`, the cadence files, the derived release).
- **declared**: a `workflows:` entry without `exception:`. Since si#864 such an entry only shapes what the kernel
  derives (a `release` entry's `name:` or `permissions:`); one that writes `jobs:` or `on:` is refused where the
  workflows are generated (`support github workflows`, and every derivation that reads `workflows:`),
  so this class holds a product still on an older kernel.
- **exception**: a `workflows:` entry that says why it is not derived, with `exception:` (si#864), or with
  `handwritten:`, the word si#864 retired, in a product still on an older kernel; the reason is shown with the
  tickets it names. Of a private repository the table only says that there is a reason (si#1405).
- **foreign**: a file no entry declares and the kernel did not write.
- **missing**: an entry whose file is not there.

{{< workflow-census.inline >}}
{{- $census := index site.Data "workflow-census" -}}
{{- if not $census -}}
  {{- errorf "with-what/workflows: src/site/data/workflow-census.json is missing or empty - run `simplon build workflows-census`" -}}
{{- end -}}
{{- if not $census.products -}}
  {{- errorf "with-what/workflows: workflow-census.json lists no product - a census that measured nothing is not a table" -}}
{{- end -}}
<p>Measured <strong>{{ $census.measured }}</strong> over {{ len $census.products }} products of
<code>{{ $census.owner }}</code>:
{{ range $i, $cls := $census.classes }}{{ if $i }}, {{ end }}{{ index $census.counts $cls }} {{ $cls }}{{ end }}.</p>
<table>
<thead><tr><th>Product</th><th>Workflow</th><th>Class</th><th>Why</th></tr></thead>
<tbody>
{{- range $census.products }}
{{- $product := . }}
{{- if not .workflows }}
<tr><td><code>{{ $product.repository }}</code></td><td colspan="3"><em>no workflow</em></td></tr>
{{- end }}
{{- range .workflows }}
<tr><td><code>{{ $product.repository }}</code></td><td><code>{{ .path }}</code></td><td>{{ .cls }}</td>
<td>{{ with .reason }}{{ . }}{{ end }}{{ if .withheld }}<em>a reason in the private repository</em>{{ else if and (eq .cls "exception") (not .tickets) }} <em>(names no ticket)</em>{{ end }}</td></tr>
{{- end }}
{{- end }}
</tbody>
</table>
{{- with $census.left_out }}
<p>Not in the table:</p>
<ul>
{{- range . }}
<li>{{ . }}</li>
{{- end }}
</ul>
{{- end }}
{{- with $census.estates }}
<p>Repositories with an estate, not in the table: {{ . }}.</p>
{{- end }}
{{< /workflow-census.inline >}}
