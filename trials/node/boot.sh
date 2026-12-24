#!/usr/bin/env bash
# Prepare a fresh Amazon Linux 2023 node (arm64 or x86-64, a local NVMe disk
# mounted at /data) for the trials: Docker with its data on /data, Python 3.12
# with the generator's pinned libraries and what the OpenSearch loader needs.
set -euo pipefail
sudo dnf install -y -q docker python3.12 python3.12-pip git jq wget
sudo mkdir -p /etc/docker /data/docker
echo '{"data-root": "/data/docker"}' | sudo tee /etc/docker/daemon.json > /dev/null
sudo systemctl start docker
sudo usermod -aG docker "$USER"
sudo sysctl -q -w vm.max_map_count=262144          # OpenSearch needs it
python3.12 -m venv /data/venv-gen                  # the corpus generator: these versions and no others
/data/venv-gen/bin/pip install -q 'duckdb==1.5.5' 'pyarrow==25.0.1' 'boto3'
python3.12 -m venv /data/venv-os                   # opensearch/ingest.py
/data/venv-os/bin/pip install -q pyarrow orjson requests
mkdir -p /data/source /data/corpus /data/harness /data/runs
echo "BOOT-DONE (log in again, or use 'sg docker', for the docker group to hold)"
