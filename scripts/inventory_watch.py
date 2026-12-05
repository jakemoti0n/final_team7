"""Bin inventory: per-class counts until emptied. Watches events.jsonl.
Reset: jump <= EMPTY_JUMP (default -30000 raw) or `touch /tmp/inventory_reset`.
State: 6_report/inventory.json {counts:{cls:n}, events:n, resets:n}.
"""
import json
import os
import time

EV = '/home/automaton/pipe/6_report/events.jsonl'
ST = '/home/automaton/pipe/6_report/inventory.json'
RESET_FLAG = '/tmp/inventory_reset'
EMPTY_JUMP = int(os.environ.get('EMPTY_JUMP', '-30000'))


def load():
    try:
        return json.load(open(ST))
    except (OSError, ValueError):
        return {'counts': {}, 'events': 0, 'resets': 0}


def save(st):
    json.dump(st, open(ST + '.tmp', 'w'), ensure_ascii=False)
    os.replace(ST + '.tmp', ST)


def main():
    st = load()
    pos = 0
    try:
        pos = os.path.getsize(EV)
    except OSError:
        pass
    while True:
        if os.path.exists(RESET_FLAG):
            os.unlink(RESET_FLAG)
            st = {'counts': {}, 'events': st['events'], 'resets': st['resets'] + 1,
                  'note': 'manual reset'}
            save(st)
            print('inventory reset', flush=True)
        try:
            size = os.path.getsize(EV)
        except OSError:
            time.sleep(5)
            continue
        if size > pos:
            with open(EV, encoding='utf-8', errors='replace') as f:
                f.seek(pos)
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get('jump', 0) <= EMPTY_JUMP:
                        st = {'counts': {}, 'events': st['events'] + 1,
                              'resets': st['resets'] + 1, 'note': 'emptied'}
                        print('auto reset on jump %s' % r.get('jump'), flush=True)
                        continue
                    for it in (r.get('items') or []):
                        c = it.get('cls', '?')
                        st['counts'][c] = st['counts'].get(c, 0) + 1
                    st['events'] += 1
                pos = size
            save(st)
        time.sleep(5)


if __name__ == '__main__':
    main()
