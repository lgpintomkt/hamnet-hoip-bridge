"""Local pending QSO records, explicit review and confirmed-only exports."""
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile('w', encoding='utf-8', newline='', dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(text)
        except BaseException:
            file.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def valid_callsign(value):
    return bool(len(value) <= 32 and re.fullmatch(r'[A-Z0-9]+(?:/[A-Z0-9]+)*', value) and re.search('[A-Z]', value) and re.search('[0-9]', value))


class QsoStore:
    def __init__(self, directory, access=''):
        self.root = Path(directory)
        self.access = access

    def record(self, dialog, reason):
        start = dialog.answered
        end = datetime.now(timezone.utc)
        key = uuid4().hex
        call = dialog.peer.upper()
        mapping = self.root / 'callsign-map.csv'
        if mapping.is_file():
            with mapping.open(encoding='utf-8-sig', newline='') as file:
                for row in csv.DictReader(file):
                    if row.get('Peer') == dialog.peer:
                        call = row.get('Callsign', '').strip().upper()
                        break
        record = dict(QsoId=key, Callsign=call if valid_callsign(call) else '', Peer=dialog.peer,
                      Direction='Incoming' if dialog.initial.remote else 'Outgoing',
                      StartUtc=start.isoformat(), EndUtc=end.isoformat(), DurationSeconds=max(0, int((end-start).total_seconds())),
                      EndReason=reason, Status='Pending', Mode='DIGITALVOICE', Propagation='INTERNET',
                      Access=self.access, Transport='HAMNET VoIP / SIP', Tunnel='WireGuard / WireProxy',
                      Name='', AudioReport='', Notes='', Band='', FrequencyMHz='', QslStatus='Not sent')
        self.save(record)

    def save(self, record):
        atomic_write(self.root / 'records' / (record['QsoId']+'.json'), json.dumps(record, indent=2, ensure_ascii=False))

    def records(self):
        return [json.loads(p.read_text(encoding='utf-8')) for p in sorted((self.root/'records').glob('*.json'))]

    def review(self, key, confirmed, callsign='', name='', report='', notes=''):
        if not re.fullmatch('[a-f0-9]{32}', key):
            raise ValueError('Invalid QSO ID')
        record = json.loads((self.root/'records'/f'{key}.json').read_text(encoding='utf-8'))
        if record['Status'] != 'Pending':
            raise ValueError('Already reviewed')
        if confirmed:
            callsign = (callsign or record['Callsign']).upper()
            if not valid_callsign(callsign):
                raise ValueError('Invalid callsign')
            record.update(Callsign=callsign, Name=name, AudioReport=report, Notes=notes)
        record['Status'] = 'Confirmed' if confirmed else 'Discarded'
        self.save(record)
        self.export()

    def export(self):
        records = sorted((r for r in self.records() if r['Status'] == 'Confirmed'), key=lambda r: r['StartUtc'])
        fields = ['QsoId','Callsign','Peer','Direction','StartUtc','EndUtc','DurationSeconds','EndReason','Status','Mode','Propagation','Access','Transport','Tunnel','Name','AudioReport','Notes','Band','FrequencyMHz','QslStatus']
        stream = io.StringIO(newline='')
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for record in records:
            writer.writerow({k: "'"+v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else v for k,v in record.items() if k in fields})
        atomic_write(self.root/'HAMNET-QSO.csv', stream.getvalue())
        lines = ['HAMNET personal VoIP log - not for RF award credit', '<ADIF_VER:5>3.1.6 <EOH>']
        for r in records:
            start, end = (datetime.fromisoformat(r[k]) for k in ('StartUtc','EndUtc'))
            values = dict(CALL=r['Callsign'], QSO_DATE=start.strftime('%Y%m%d'), TIME_ON=start.strftime('%H%M%S'), QSO_DATE_OFF=end.strftime('%Y%m%d'), TIME_OFF=end.strftime('%H%M%S'), MODE='DIGITALVOICE', PROP_MODE='INTERNET', NAME=r['Name'], COMMENT=' | '.join(filter(None, (r['Transport'],r['Access'],r['Tunnel'],r['AudioReport'],r['Notes'],r['EndReason']))))
            parts = []
            for k,v in values.items():
                v = v.encode('ascii','replace').decode('ascii').replace('<','(').replace('>',')')
                if v:
                    parts.append(f'<{k}:{len(v)}>{v}')
            lines.append(' '.join(parts)+' <EOR>')
        atomic_write(self.root/'HAMNET-QSO.adi', '\n'.join(lines)+'\n')
