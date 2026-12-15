"""Elgin shifts shared by both inspection instances and the API."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import tempfile

MANAUS = timezone(timedelta(hours=-4), 'America/Manaus')
HOURS = {'1': ('07:00', '15:20'), '2': ('15:20', '23:27'), '3': ('23:27', '07:00')}


def now_local():
    return datetime.now(MANAUS)


def current_shift(now=None):
    now = now or now_local()
    if now.tzinfo is not None:
        now = now.astimezone(MANAUS)
    minute = now.hour * 60 + now.minute
    return '1' if 420 <= minute < 920 else '2' if 920 <= minute < 1407 else '3'


def load_settings(root):
    path = Path(root) / 'configs' / 'production_shifts.json'
    defaults = {key: {'enabled': True, 'reason': ''} for key in HOURS}
    if not path.exists():
        return defaults
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        for key in HOURS:
            entry = data[key]
            if not isinstance(entry['enabled'], bool):
                raise ValueError('enabled must be boolean')
            reason = str(entry.get('reason', '')).strip()
            if not entry['enabled'] and not reason:
                raise ValueError('disabled shift requires reason')
            defaults[key] = {'enabled': entry['enabled'], 'reason': reason}
        return defaults
    except (OSError, ValueError, KeyError, TypeError):
        return {key: {'enabled': False, 'reason': 'Configuração de turnos inválida. Solicite revisão à liderança.'} for key in HOURS}


def save_settings(root, data):
    for key in HOURS:
        if not isinstance(data[key]['enabled'], bool):
            raise ValueError('Estado de turno inválido.')
        if not data[key]['enabled'] and not str(data[key].get('reason', '')).strip():
            raise ValueError(f'Informe o motivo do bloqueio do turno {key}.')
    directory = Path(root) / 'configs'
    directory.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=directory, suffix='.tmp', prefix='shifts_')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(name, directory / 'production_shifts.json')
    finally:
        if os.path.exists(name):
            os.unlink(name)


def schedule_status(root, now=None):
    now = now or now_local()
    shift = current_shift(now)
    settings = load_settings(root)
    access = shift_access(root, now)[1]
    return {'current': shift, 'timezone': 'America/Manaus', 'extra': load_extra(root),
            'extra_active': access['extra'], 'active_extras': access['extras'],
            'active_work': active_work(root, now),
            'shifts': {key: dict(settings[key], start=hours[0], end=hours[1]) for key, hours in HOURS.items()}}


def load_extra(root):
    try:
        data = json.loads((Path(root) / 'configs' / 'production_extra.json').read_text(encoding='utf-8'))
        if data.get('version') == 2:
            validate_weekly_extra(data)
            return data
        datetime.strptime(data['date'], '%Y-%m-%d')
        if not isinstance(data['enabled'], bool):
            raise ValueError('enabled')
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return {'enabled': False, 'date': '', 'reason': ''}


def save_extra(root, enabled, date, reason):
    datetime.strptime(date, '%Y-%m-%d')
    if enabled and not reason.strip():
        raise ValueError('Informe o motivo da liberação de extra.')
    directory = Path(root) / 'configs'
    directory.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=directory, suffix='.tmp', prefix='extra_')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'enabled': bool(enabled), 'date': date, 'reason': reason.strip()}, stream, ensure_ascii=False)
        os.replace(name, directory / 'production_extra.json')
    finally:
        if os.path.exists(name):
            os.unlink(name)


def extra_active(root, now=None):
    return bool(active_extras(root, now))


def active_extras(root, now=None):
    now = now or now_local()
    if now.tzinfo is not None:
        now = now.astimezone(MANAUS)
    extra = load_extra(root)
    if extra.get('version') != 2:
        if (extra['enabled'] and extra['date'] == now.date().isoformat()
                and 920 <= now.hour * 60 + now.minute < 1020):
            return [{'shift': '1', 'start': '15:20', 'end': '17:00'}]
        return []
    return weekly_active(extra, now)


def weekly_active(extra, now):
    result = []
    for shift, rule in extra['rules'].items():
        for offset in (0, 1):
            day = now.date() - timedelta(days=offset)
            slot = rule['days'][str(day.weekday())]
            if not slot['enabled'] or day.isoformat() in rule['excluded_dates']:
                continue
            start = datetime.combine(day, datetime.strptime(slot['start'], '%H:%M').time(), tzinfo=now.tzinfo)
            end = datetime.combine(day, datetime.strptime(slot['end'], '%H:%M').time(), tzinfo=now.tzinfo)
            if end <= start:
                end += timedelta(days=1)
            if start <= now < end:
                result.append(dict(shift=shift, start=slot['start'], end=slot['end']))
    return result


def default_weekly_extra():
    return {'version': 2, 'rules': {shift: {
        'days': {str(day): {'enabled': False, 'start': HOURS[shift][1],
                           'end': ('16:00' if day == 4 else '17:00') if shift == '1' else '01:00' if shift == '2' else '09:00'} for day in range(7)},
        'excluded_dates': []} for shift in HOURS}}


def validate_weekly_extra(data):
    for shift in HOURS:
        rule = data['rules'][shift]
        for day in range(7):
            slot = rule['days'][str(day)]
            if not isinstance(slot['enabled'], bool):
                raise ValueError('Marcação de dia inválida.')
            for key in ('start', 'end'):
                parsed = datetime.strptime(slot[key], '%H:%M')
                if parsed.strftime('%H:%M') != slot[key]:
                    raise ValueError('Use horários HH:MM.')
            if slot['start'] == slot['end']:
                raise ValueError('Início e fim do extra não podem ser iguais.')
        for date in rule['excluded_dates']:
            datetime.strptime(date, '%Y-%m-%d')


def save_weekly_extra(root, data, filename='production_extra.json'):
    validate_weekly_extra(data)
    directory = Path(root) / 'configs'
    directory.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=directory, suffix='.tmp', prefix='extra_')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(name, directory / filename)
    finally:
        if os.path.exists(name): os.unlink(name)


def shift_access(root, now=None):
    now = now or now_local()
    shift = current_shift(now)
    entry = load_settings(root)[shift]
    work = active_work(root, now)
    extras = [item for item in active_extras(root, now) if item['shift'] not in {w['shift'] for w in work}]
    return shift, dict(entry, enabled=entry['enabled'] or bool(extras) or bool(work), extra=bool(extras), extras=extras, work=work)


def default_work():
    data = default_weekly_extra()
    for shift, rule in data['rules'].items():
        for day, slot in rule['days'].items():
            slot['start'], slot['end'] = HOURS[shift]
            if shift == '1':
                slot.update(enabled=int(day) < 5, start='07:00', end='16:00' if day == '4' else '17:00')
    return data


def load_work(root):
    path = Path(root) / 'configs' / 'production_work.json'
    if not path.exists():
        return default_work()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        validate_weekly_extra(data)
        return data
    except (OSError, ValueError, KeyError, TypeError):
        data = default_work()
        for rule in data['rules'].values():
            for slot in rule['days'].values(): slot['enabled'] = False
        return data


def active_work(root, now=None):
    now = now or now_local()
    if now.tzinfo is not None: now = now.astimezone(MANAUS)
    return weekly_active(load_work(root), now)
