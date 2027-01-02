#!/usr/bin/env bash
# Build and check the image of src/docker/documents, and publish it with `push` (si#1499).
#
#   src/shell/image/documents.sh check [linux/amd64]     builds for the platforms, runs each, publishes nothing
#   src/shell/image/documents.sh push                    the same for both, then pushes and prints the digest for pins.py
#
# The tag says what is in the image. One that is published is never written again: a product's pin would name other content.
set -euo pipefail
cd "$(dirname "$0")/../../docker/documents"

image=ghcr.io/marcozwyssig/simplon-documents
tag=3.5.0-d2-0.12.2
mode="${1:-}"
platforms="${2:-linux/amd64 linux/arm64}"
case "$mode" in check) ;; push) platforms="linux/amd64 linux/arm64" ;; *) echo "usage: documents.sh check [<platform>] | push" >&2; exit 2 ;; esac

if [ "$mode" = push ]; then
    # "not there" and "could not ask" are two answers, and only the first one lets the push go on
    if said="$(docker buildx imagetools inspect "$image:$tag" 2>&1)"; then
        echo "documents.sh: $image:$tag is published already; a new content needs a new tag" >&2; exit 1
    fi
    case "$said" in *": not found"*) ;;
        *) echo "documents.sh: cannot tell whether $image:$tag is published, so nothing is pushed: $said" >&2; exit 1 ;;
    esac
fi

builder=simplon-documents-$$
work="$(mktemp -d)"
trap 'docker buildx rm "$builder" >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
docker buildx create --name "$builder" --driver docker-container \
    --driver-opt image=moby/buildkit:v0.33.1@sha256:cec9f139f45e93c5c69c60f8b07cfad9f43f4ef6b6a6cd917527fea5ff2e3dea >/dev/null
mkdir -p "$work/docs"
cat > "$work/docs/a.adoc" <<'ADOC'
= A

[plantuml, one, format=svg]
----
@startuml
a -> b
@enduml
----

[d2, two, format=svg]
----
a -> b
----
ADOC
cat > "$work/c.groovy" <<'GROOVY'
outputPath = 'build'
inputPath = 'docs'
inputFiles = [[file: 'a.adoc', formats: ['html', 'pdf']]]
taskInputsDirs = ['docs']
GROOVY
chmod -R a+rwX "$work"

for platform in $platforms; do
    here="$image:check-${platform#linux/}"
    docker buildx build --builder "$builder" --platform "$platform" --tag "$here" --load .
    echo "documents.sh: $platform: Asciidoctor renders both diagrams"
    docker run --rm --platform "$platform" --network none --user 4321:4321 --read-only --tmpfs /tmp --volume "$work:/project:ro" \
        --entrypoint asciidoctor-ruby "$here" -e '
            require "asciidoctor"; require "asciidoctor-diagram"
            $stdout.dup.close                  # needs the native library
            Asciidoctor.convert_file("/project/docs/a.adoc", safe: :unsafe, mkdirs: true, to_dir: "/tmp/o")
            there = Dir["/tmp/o/*.svg"].map { |each| File.basename(each) }.sort
            there == %w(one.svg two.svg) or abort("diagrams: #{there}")'
done
# docToolchain whole, where nothing is emulated: under emulation it takes six minutes
own="linux/$(docker version --format '{{.Server.Arch}}')"
case " $platforms " in *" $own "*)
    echo "documents.sh: $own: docToolchain writes HTML and PDF"
    docker run --rm --platform "$own" --network none --user "$(id -u):$(id -g)" --volume "$work:/project" "$image:check-${own#linux/}" \
        doctoolchain . generateHTML generatePDF -PmainConfigFile=c.groovy
    for each in html5/a.html pdf/a.pdf images/one.svg images/two.svg; do
        [ -s "$work/build/$each" ] || { echo "documents.sh: docToolchain wrote no $each" >&2; exit 1; }
    done ;;
esac

[ "$mode" = push ] || { echo "documents.sh: checked, nothing published"; exit 0; }
docker buildx build --builder "$builder" --platform linux/amd64,linux/arm64 \
    --tag "$image:$tag" --push .
digest="$(docker buildx imagetools inspect "$image:$tag" --format '{{.Manifest.Digest}}')"
echo "documents.sh: published $image:$tag@$digest"
