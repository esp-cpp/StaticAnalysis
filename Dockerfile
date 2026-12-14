# Pinned to a digest: `latest` changes under us (the 2026-12-13 image brought
# a newer cppcheck that reports hundreds of new issues on unchanged code).
# To update, pick the new digest deliberately and fix / suppress what it finds.
# This digest was `latest` from before 2026-12-13.
FROM jdomagala/static_analysis@sha256:7e3e5cd63ff227941aa7631e2d2d08e1beb91ba847491a2671f9da1e9423e22e

WORKDIR /src

COPY src/*.py ./

COPY *.sh ./
RUN chmod +x *.sh


ENTRYPOINT ["/src/entrypoint.sh"]
