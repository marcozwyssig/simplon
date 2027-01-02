# The image `build:documents` and `test:asciidoc` run in (si#1499): docToolchain and D2, each in a pinned version, for
# amd64 and arm64. A product does not name it: `simplon.adapters.pins` does, by digest.
#
# docToolchain publishes its image for amd64 only. What that adds to Java is jars and Ruby gems, the same on each platform,
# so they are copied out of the original, by digest. Its base is not: on Alpine, arm64, Gradle's own
# `libnative-platform-file-events.so` crashes the JVM (measured 2027-01-02), and on Ubuntu it runs.
#
# TO MOVE A VERSION: change it here, with its digest or checksums, then the tag in src/shell/image/documents.sh, merge, start
# the workflow `documents-image`, and write the digest it prints into pins.py.
FROM --platform=linux/amd64 doctoolchain/doctoolchain:v3.5.0@sha256:5a69523b53a61096f37227e790af82b40cd50d720f5f9868b0b5413692f55f60 AS doctoolchain

FROM eclipse-temurin:17-jdk-noble@sha256:e1023fefc4dc08fe5d48911edd23a43534c131cd06565857761a6485c59066c4

LABEL org.opencontainers.image.title="simplon-documents" \
      org.opencontainers.image.description="docToolchain and D2, for the documents of a simplon product." \
      org.opencontainers.image.source="https://github.com/marcozwyssig/simplon"

RUN apt-get update \
 && apt-get install --yes --no-install-recommends ca-certificates curl fontconfig fonts-dejavu-core git graphviz \
 && rm -rf /var/lib/apt/lists/*

ARG D2_VERSION=0.12.2
RUN arch="$(dpkg --print-architecture)" \
 && case "$arch" in \
      amd64) sum=27655339b1e04f793376067a4da81e72fc8b1ac3a215831b1cfb2c0916eff45f ;; \
      arm64) sum=71432777d55db3cfedb28040cb3948ac83d84e15614e02a2579caa89568b814b ;; \
      *) echo "no D2 for $arch" >&2; exit 1 ;; esac \
 && curl -fsSL "https://github.com/terrastruct/d2/releases/download/v$D2_VERSION/d2-v$D2_VERSION-linux-$arch.tar.gz" -o /tmp/d2.tgz \
 && echo "$sum  /tmp/d2.tgz" | sha256sum -c - \
 && mkdir /tmp/d2 && tar -xzf /tmp/d2.tgz -C /tmp/d2 --strip-components=1 \
 && install -m 0755 /tmp/d2/bin/d2 /usr/local/bin/d2 \
 && rm -r /tmp/d2 /tmp/d2.tgz

RUN groupadd --system dtcgroup && useradd --system --gid dtcgroup --home-dir /home/dtcuser dtcuser
COPY --from=doctoolchain --chown=dtcuser:dtcgroup /home/dtcuser /home/dtcuser

# The same Asciidoctor as docToolchain's own run takes, for a script of Ruby's: `test:asciidoc` asks it for its messages.
COPY asciidoctor-ruby /usr/local/bin/asciidoctor-ruby
RUN mkdir -p /usr/local/lib/jffi /tmp/jffi && cd /tmp/jffi \
 && jar xf /home/dtcuser/.gradle/caches/modules-2/files-2.1/org.jruby/jruby-complete/9.4.7.0/*/jruby-complete-9.4.7.0.jar "jni/$(uname -m)-Linux" \
 && mv "jni/$(uname -m)-Linux"/*.so /usr/local/lib/jffi/ && rm -r /tmp/jffi
RUN asciidoctor-ruby -e 'require "asciidoctor"; require "asciidoctor-diagram"; puts Asciidoctor::VERSION'

# The container runs as the caller, whoever that is, so nothing may need a home of its own to write to.
ENV LC_CTYPE=en_US.UTF-8 HOME=/home/dtcuser GRADLE_USER_HOME=/home/dtcuser/.gradle XDG_CACHE_HOME=/tmp/cache \
    PATH="/home/dtcuser/docToolchain/bin:${PATH}"
USER dtcuser
WORKDIR /project
