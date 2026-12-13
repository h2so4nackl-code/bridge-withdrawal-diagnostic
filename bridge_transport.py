"""Small bounded curl client for pinned, read-only public testnet endpoints."""
import json
import shutil
import subprocess
import sys

from tracker import LIMIT, SHELL, Unavailable, decode, hx, require

QUERY_FIELDS = {
    "transaction": "id aborted out_messages {id dst}",
    "message": {"id dst dst_transaction {id}", "id boc dst block_id src_transaction {id block_id}"},
}


def curl_json(url, payload, approved_hosts):
    require(url in approved_hosts, "only configured public testnet endpoints are allowed")
    exe=shutil.which("curl.exe" if sys.platform=="win32" else "curl")
    if not exe:
        raise Unavailable("curl was not found")
    request=json.dumps(payload).encode()
    try:
        # -q must be first: never load a user's curl configuration.
        done=subprocess.run([exe,"-q","--fail","--silent","--show-error","--max-time","12",
                             "--proto","=https","--max-filesize",str(LIMIT),
                             "--header","Content-Type: application/json","--data-binary","@-",url],
                            input=request,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=14)
    except (OSError,subprocess.TimeoutExpired) as err:
        raise Unavailable("curl request unavailable") from err
    if done.returncode or len(done.stdout)>LIMIT:
        raise Unavailable("curl request unavailable")
    return decode(done.stdout)


def shellnet_query(url, field, key, selection, fixture):
    require(url == SHELL and not fixture, "only the documented public Shellnet endpoint is allowed")
    require((field == "transaction" and selection == QUERY_FIELDS["transaction"])
            or (field == "message" and selection in QUERY_FIELDS["message"]), "unsupported Shellnet query")
    h=hx(key,64,"lookup hash")
    query=f'{{blockchain{{{field}(hash:"{h}"){{{selection}}}}}}}'
    result=curl_json(url,{"query":query},{SHELL})
    require(isinstance(result,dict) and not result.get("errors"), "Shellnet query failed or was refused")
    return result["data"]["blockchain"][field]
