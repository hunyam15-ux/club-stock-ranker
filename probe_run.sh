set -eo pipefail
python probe_tmp.py load lev us kr 2>&1 | grep -v Warning
