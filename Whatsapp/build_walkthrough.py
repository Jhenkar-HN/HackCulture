"""Export one synthetic run for GitHub Pages. Never use the tester database."""
from pathlib import Path
from base64 import b64decode
import json
import shutil

from demo import Chat, SAMPLES, UI

out = Path(__file__).resolve().parents[1] / 'docs'
chat = Chat(sample_only=True)
bill = SAMPLES / 'invoices' / '02_ganesh.png'
def upload(path):
    return chat.upload(path.name, path.read_bytes())
def press(key):
    return chat.message('interactive', {'button_reply': {'id': key + '.1'}})
def say(body):
    return chat.message('text', {'body': body})

try:
    steps = [upload(bill), press('save'), upload(SAMPLES / 'gstr2b_2026-10.json'),
             say('report 2026-10'), press('ims_no'), press('approve'),
             upload(SAMPLES / 'gstr2b_2026-11.json'), say('activity')]
    assert 'resolved' in str(steps[-1]) and '2700.00' in str(steps[3])
    audio = steps[3][-1].get('audio')
    if audio:
        (out / 'summary.ogg').write_bytes(b64decode(audio))
        steps[3][-1] = {'audio': 'summary.ogg'}
    (out / 'case.json').write_text(json.dumps(steps, ensure_ascii=False, indent=2), encoding='utf-8')
    shutil.copyfile(bill, out / 'bill.png')
    for name in ['store.svg','doodles.svg','welcome.ogg']:
        shutil.copyfile(UI / name, out / name)
finally:
    chat.engine.dispose()
    chat.folder.cleanup()
