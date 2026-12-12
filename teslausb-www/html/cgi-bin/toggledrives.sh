#!/bin/bash

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly script_dir
# shellcheck source=teslausb-www/html/cgi-bin/cgi-common.sh
source "$script_dir/cgi-common.sh"

cgi_require_mutation

# New clients specify the intended state. A reconnect between displaying a
# button and submitting it must never turn Connect into Disconnect.
case "${1:-}" in
  connect|disconnect)
    cgi_require_method POST
    [[ $# == 1 && -z "${QUERY_STRING:-}" ]] || cgi_error '400 Bad Request' 'USB actions take no query arguments.'
    if [[ "$1" == connect ]]; then action=gadget-enable; else action=gadget-disable; fi
    ;;
  '')
    # Backwards compatibility for separately distributed legacy clients.
    if [[ -e /sys/kernel/config/usb_gadget/teslausb/ ]]; then action=gadget-disable; else action=gadget-enable; fi
    ;;
  *) cgi_error '400 Bad Request' 'Unknown USB action.' ;;
esac

result=0
sudo -n /usr/local/sbin/teslausb-web-sudo "$action" &> /dev/null || result=$?
case "$result" in
  0) cgi_ok 'USB drive request completed. Refresh status to check the vehicle connection.' ;;
  75) cgi_error '409 Conflict' 'Another USB operation is running. Refresh status and try again.' ;;
  *) cgi_error '500 Internal Server Error' 'Could not verify the requested USB state. Refresh status before retrying.' ;;
esac
