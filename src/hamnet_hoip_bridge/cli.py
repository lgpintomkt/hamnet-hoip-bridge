"""Command-line interface. Native SIP bindings are loaded only for bridge mode."""
import argparse
import logging
from logging.handlers import RotatingFileHandler
import sys
from .config import load_gateway, credentials, bridge_pin
from .qso import QsoStore


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hamnet-hoip')
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--log-file', help='Optional local diagnostic log')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('gateway')
    sub.add_parser('bridge')
    sub.add_parser('qso-list')
    review = sub.add_parser('qso-review')
    review.add_argument('id')
    decision = review.add_mutually_exclusive_group(required=True)
    decision.add_argument('--confirm', action='store_true')
    decision.add_argument('--discard', action='store_true')
    for arg in ('callsign','name','report','notes'):
        review.add_argument('--'+arg, default='')
    sub.add_parser('qso-export')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    try:
        if args.log_file:
            logging.getLogger().addHandler(RotatingFileHandler(args.log_file, maxBytes=1_000_000, backupCount=2, encoding='utf-8'))
        cfg = load_gateway(args.config)
        if args.command == 'gateway':
            from .gateway import run_gateway
            run_gateway(cfg)
        elif args.command == 'bridge':
            try:
                from .bridge import run_bridge
            except ImportError:
                print('PJSUA2 bindings are required for bridge mode.', file=sys.stderr)
                return 1
            host = f'{cfg.pbx_address}:{cfg.pbx_port}'
            hamnet = credentials('HAMNET', host)
            if hamnet.host not in (host, cfg.pbx_address if cfg.pbx_port == 5060 else host):
                raise ValueError('HAMNET SIP host must match gateway PBX')
            run_bridge(hamnet, credentials('HOIP'), bridge_pin(), cfg.sip_port, cfg.client_port)
        else:
            store = QsoStore(cfg.qso_directory)
            if args.command == 'qso-list':
                for record in store.records():
                    print(record['QsoId'], record['Status'], record['Callsign'], record['StartUtc'])
            elif args.command == 'qso-review':
                store.review(args.id, args.confirm, args.callsign, args.name, args.report, args.notes)
            else:
                store.export()
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        # Avoid echoing raw native exceptions, SIP identities or configuration secrets.
        logging.error('Command failed (%s). Check local configuration and dependencies.', type(exc).__name__)
        return 1
