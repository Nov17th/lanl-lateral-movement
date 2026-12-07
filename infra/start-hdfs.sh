#!/usr/bin/env bash
set -euo pipefail

case "${1:-}" in
  namenode)
    if [[ ! -f /data/name/current/VERSION ]]; then
      if [[ -n "$(ls -A /data/name)" ]]; then
        echo "NameNode volume is nonempty but has no VERSION; refusing to format." >&2
        exit 1
      fi
      hdfs namenode -format -nonInteractive -clusterid lanl-hdfs
    fi
    exec hdfs namenode
    ;;
  datanode)
    exec hdfs datanode
    ;;
  *)
    echo "Usage: start-hdfs.sh namenode|datanode" >&2
    exit 2
    ;;
esac
