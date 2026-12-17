#!/usr/bin/env python3
"""Bridge Withdrawal Diagnostic: a common entry point for the read-only tools."""
import argparse
import importlib
import sys

VERSION = "5.0.0"
COMMANDS = {"review":"bridge_review", "mainnet-preflight":"bridge_mainnet", "source":"bridge_diagnose", "destination":"bridge_destination", "batch":"bridge_batch",
            "audit":"bridge_audit", "origin":"bridge_origin", "verify-link":"bridge_link", "verify-zk":"bridge_zk", "anchor":"bridge_anchor", "history":"bridge_history", "bundle":"bridge_bundle", "inclusion":"bridge_evm_inclusion", "timeline":"bridge_timeline", "prove-zk":"bridge_zk_offline", "prove-destination-zk":"bridge_destination_zk", "diagnose-zk":"bridge_diagnose_zk", "doctor":"bridge_doctor", "verify-state":"bridge_zk_state", "capture-state":"bridge_state_capture", "capture-live-state":"bridge_state_live", "import-state":"bridge_state_import", "case":"bridge_casebook", "corroborate":"bridge_corroborate", "report":"bridge_report", "support":"bridge_support"}


def main():
    p=argparse.ArgumentParser(description=__doc__,usage="bridge.py [--version] {review,mainnet-preflight,source,destination,batch,audit,case,corroborate,origin,verify-link,verify-zk,anchor,history,bundle,inclusion,timeline,prove-zk,prove-destination-zk,diagnose-zk,doctor,verify-state,capture-state,capture-live-state,import-state,report,support} ...")
    p.add_argument("--version",action="version",version=f"%(prog)s {VERSION}")
    if len(sys.argv)==1 or sys.argv[1] in {"-h","--help","--version"}:
        p.parse_args()
        p.print_help()
        return 0
    command=sys.argv[1]
    if command not in COMMANDS:
        p.error(f"unknown command {command!r}")
    sys.argv=[sys.argv[0]+" "+command,*sys.argv[2:]]
    return importlib.import_module(COMMANDS[command]).main()


if __name__=="__main__":
    sys.exit(main())
