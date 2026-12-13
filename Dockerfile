# Pinned by digest: a mutable tag can change under an unchanged build, so the
# image would silently ship a different interpreter, base OS or C library than
# the one that was reviewed (issue #70). The Docker Dependabot entry updates it.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

LABEL org.opencontainers.image.source="https://github.com/SwordfishTrumpet/homewizard-cli"
LABEL org.opencontainers.image.description="Command-line tool for the HomeWizard P1 Meter"

# Build from the checkout, not from the index: `pip install homewizard-cli`
# installed whatever release PyPI served at build time, so an image built from
# a commit or tag could silently contain different code (issue #31).
WORKDIR /app
COPY pyproject.toml README.md ./
COPY homewizard_cli ./homewizard_cli
RUN pip install --no-cache-dir .

# Run as an unprivileged user: the tool only reads the meter over the network
# and writes to stdout, so root buys nothing and hands a compromised process the
# container's whole view (issue #68). The uid and gid are explicit because a
# name-only USER is refused by a runAsNonRoot admission policy.
RUN groupadd --gid 10001 meter \
    && useradd --create-home --uid 10001 --gid 10001 meter
USER 10001:10001

ENTRYPOINT ["homewizard-cli"]
CMD ["--help"]
