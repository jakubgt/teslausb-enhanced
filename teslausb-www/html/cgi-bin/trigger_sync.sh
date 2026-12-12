#!/bin/bash

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly script_dir
# shellcheck source=teslausb-www/html/cgi-bin/cgi-common.sh
source "$script_dir/cgi-common.sh"

cgi_require_mutation
# Older services do not publish a configured flag. Keep compatibility until
# the service explicitly reports a disabled archive, including after reboot.
if archive_status=$(cgi_archive_status "${ARCHIVE_STATUS_FILE:-/mutable/teslausb/archive-status.json}") &&
   [[ "$archive_status" =~ \"configured\"[[:space:]]*:[[:space:]]*false[[:space:]]*[,}] ]]
then
  cgi_error '409 Conflict' 'No archive destination is configured. Set one up before requesting a sync.'
fi
if ! touch /tmp/archive_is_unreachable
then
  cgi_error '500 Internal Server Error' 'Unable to trigger archive sync.'
fi

if [[ "${TESLAUSB_API_RESPONSE:-}" == json ]]
then
  cgi_ok 'Archive sync triggered.' '202 Accepted'
else
  exec "$script_dir/reload.sh" 'Sync triggered'
fi
