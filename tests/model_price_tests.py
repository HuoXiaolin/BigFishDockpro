"""Exercise the actual Qt editor and AI helper with temporary prices and offline usage."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt5.QtCore import QObject, QProcess, QProcessEnvironment
from PyQt5.QtWidgets import QMessageBox


def run(app, output, checks, executable=None):
    from resource_deck import DeckBridge, deck_program
    from resource_model_prices import PriceDialog
    from resource_options import DEFAULTS
    from deck_runtime import installed_runtime

    with TemporaryDirectory(prefix='dock-price-') as root:
        owner = QObject()
        owner.cfg = dict(DEFAULTS, resource_enabled=False, resource_ai=False, resource_ai_tray=False,
                         resource_music=False, resource_ai_providers=['Pi'], resource_ai_price_auto=False)
        owner.runtime = SimpleNamespace(dock=SimpleNamespace(preview=False), api=SimpleNamespace(CONFIG_DIR=root))
        owner.window = None
        owner.display = Mock()
        data = Path(root) / 'deck-data'
        data.mkdir()
        catalog = data / 'model-prices.json'
        manual = data / 'manual-model-prices.json'
        now = datetime.now(timezone.utc).isoformat()
        prices = dict(Input=.00000125, Output=.000002, CacheRead=None, CacheWrite=None, CacheWriteHour=None)
        stale = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        catalog.write_text(json.dumps(dict(updatedAt=stale,models=[
            dict(Model=name, Prices=prices, Tiers=[]) for name in ('abc/demo','vendor/example')])), 'utf8')
        original = catalog.read_bytes()
        sessions = Path(root) / 'pi'
        sessions.mkdir()
        entry = dict(type='usage', timestamp=now, model='vendor/example')
        (sessions/'usage.jsonl').write_text('\n'.join(json.dumps(row) for row in [
            dict(entry,id='1',usage=dict(input=1000000,output=100000)),
            dict(entry,id='2',usage=dict(input=500000,output=12,cost=dict(total=.01)))])+'\n','utf8')
        env = QProcessEnvironment.systemEnvironment()
        env.insert('PI_CODING_AGENT_SESSION_DIR', str(sessions))
        env.insert('HTTPS_PROXY', 'http://127.0.0.1:1')
        env.insert('NO_PROXY', '')
        bridge = DeckBridge(owner)
        bridge.price_editor = True
        statuses = []
        bridge.price_status.connect(statuses.append)
        process = bridge.process
        dialog = PriceDialog(None, bridge, 'example')

        def wait(condition):
            until = monotonic()+16
            while not condition() and monotonic()<until:
                app.processEvents()
                sleep(.015)
            assert condition(), (bridge.ai_status, dialog.status.text(), dialog.catalog.text(),
                                 dialog.model.currentText(), [row.get('week') for row in bridge.providers])
            app.processEvents()

        def cost(expected):
            return bool(bridge.providers and bridge.providers[0]['week']['cost']==expected)

        runtime = installed_runtime() or Path(__file__).resolve().parents[2] / 'toolchain/dotnet'
        try:
            with patch('resource_deck.deck_program',return_value=executable or deck_program()), \
                 patch('deck_runtime.installed_runtime',return_value=runtime), \
                 patch.object(QProcessEnvironment,'systemEnvironment',return_value=env):
                dialog.show()
                bridge.configure()
                wait(dialog.download.isEnabled)
                assert len(dialog.models)==2 and dialog.model.currentText()=='vendor/example'
                assert float(dialog.fields['input'].text()) == 1.25
                dialog.grab().save(str(output/'prices.png'))
                owner.cfg.update(resource_ai=True, resource_enabled=True)
                bridge.configure()
                wait(lambda: cost(1.46))
                assert not any(row['busy'] for row in statuses)
                owner.cfg['resource_ai_price_auto'] = True
                bridge.configure()
                wait(lambda: any(row['busy'] for row in statuses) and dialog.download.isEnabled() and statuses[-1]['error'])
                revision = bridge.ai_revision
                bridge.refresh()
                wait(lambda: bridge.ai_revision > revision)
                assert sum(row['busy'] for row in statuses)==1 and catalog.read_bytes()==original
                checks.append('关闭自动更新时过期目录不联网，启用后发起更新，失败后普通刷新不重复下载')
                dialog.fields['input'].setText('-2')
                dialog.save.click()
                wait(dialog.download.isEnabled)
                assert not manual.exists() and '非负' in dialog.status.text()
                for key,val in zip(dialog.fields,('3.5','9.75','0.125','0','')):
                    dialog.fields[key].setText(val)
                dialog.save.click()
                wait(lambda: dialog.download.isEnabled() and dialog.current().get('manual') and cost(4.485))
                assert json.loads(manual.read_text('utf8'))[0]['Prices']['Input']==.0000035
                dialog.grab().save(str(output/'prices-manual.png'))
                checks.append('AI 关闭时可查看价格，按模型预选、输入校验、手动保存后重新计费，保留账单已有费用')
                dialog.download.click()
                wait(dialog.download.isEnabled)
                assert catalog.read_bytes()==original and dialog.current()['manual'] and dialog.status.text()
                with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
                    dialog.restore.click()
                wait(lambda: dialog.download.isEnabled() and not dialog.current().get('manual') and cost(1.46))
                assert json.loads(manual.read_text('utf8'))==[]
                assert float(dialog.fields['input'].text())==1.25
                checks.append('断网手动刷新保留原目录和手动单价，取消覆盖后恢复缓存价并重新估算')
                dialog.model.setEditText('local/new-model')
                dialog.fields['input'].setText('0')
                dialog.fields['output'].setText('0.025')
                dialog.save.click()
                wait(lambda: dialog.download.isEnabled() and dialog.current().get('manual'))
                assert dialog.current()['output']==.025 and len(dialog.models)==3
                checks.append('支持录入目录外模型和零单价')
        finally:
            dialog.close()
            dialog.deleteLater()
            bridge.close()
            if process.state()!=QProcess.NotRunning:
                assert process.waitForFinished(5000)

    codex_local_prices(app, output, checks, executable)


def codex_local_prices(app, output, checks, executable=None):
    """New PC with three unrelated manual prices, no catalog and no signed-in account."""
    from resource_deck import DeckBridge, deck_program
    from resource_model_prices import PriceDialog
    from resource_options import DEFAULTS
    from resource_pages import cost_note
    from resource_usage import aggregate
    from deck_runtime import installed_runtime

    with TemporaryDirectory(prefix='dock-codex-prices-') as root:
        owner = QObject()
        owner.cfg = dict(DEFAULTS, resource_enabled=True, resource_ai=True, resource_ai_tray=False,
                         resource_music=False, resource_ai_providers=['Codex'], resource_ai_price_auto=True)
        owner.runtime = SimpleNamespace(dock=SimpleNamespace(preview=False), api=SimpleNamespace(CONFIG_DIR=root))
        owner.window = None
        owner.display = Mock()
        data = Path(root) / 'deck-data'
        data.mkdir()
        manual = data / 'manual-model-prices.json'
        existing = [dict(Model='moonshotai/'+name, Tiers=[],
                         Prices=dict(Input=.000003, Output=.000015, CacheRead=.0000003, CacheWrite=None, CacheWriteHour=None))
                    for name in ('kimi-k3','kimi-k3.1-pro','kimi-k3.1-pro-highspeed')]
        manual.write_text(json.dumps(existing), 'utf8')
        home = Path(root) / 'codex'
        sessions = home / 'sessions'
        sessions.mkdir(parents=True)
        now = datetime.now(timezone.utc).isoformat()
        model = 'gpt-6.3-astra'
        with (sessions / 'offline.jsonl').open('w', encoding='utf8') as log:
            for i in range(1397):
                payload = dict(session_id='local', response_id=f'local-{i}', model=model,
                               usage=dict(input_tokens=177000, cached_input_tokens=175000, output_tokens=400))
                print(json.dumps(dict(timestamp=now, type='token_usage_record', payload=payload)), file=log)
        env = QProcessEnvironment.systemEnvironment()
        env.insert('CODEX_HOME', str(home))
        env.insert('HTTPS_PROXY', 'http://127.0.0.1:1')
        env.insert('NO_PROXY', '')
        bridge = DeckBridge(owner)
        bridge.price_editor = True
        dialog = PriceDialog(None, bridge, model + '-2026-12-01')
        runtime = installed_runtime() or Path(__file__).resolve().parents[2] / 'toolchain/dotnet'

        def wait(condition):
            until = monotonic()+20
            while not condition() and monotonic()<until:
                app.processEvents()
                sleep(.01)
            assert condition(), (bridge.ai_status, dialog.status.text(), dialog.catalog.text(),
                                 dialog.model.currentText(), [row.get('week') for row in bridge.providers])

        def total():
            return bridge.providers[0]['today'] if bridge.providers else {}

        try:
            with patch('resource_deck.deck_program',return_value=executable or deck_program()), \
                 patch('deck_runtime.installed_runtime',return_value=runtime), \
                 patch.object(QProcessEnvironment,'systemEnvironment',return_value=env):
                dialog.show()
                bridge.configure()
                wait(lambda: total().get('records') == 1397 and dialog.download.isEnabled() and dialog.status.text())
                assert not (data/'model-prices.json').exists() and dialog.current()['builtIn']
                assert dialog.model.currentText() == 'openai/'+model and '内置' in dialog.kind.text()
                assert all(item['Model'] in dialog.models for item in existing)
                assert total()['unpriced'] == 0 and total()['builtIn'] == 1397
                for period in ('today', 'week', 'all'):
                    summary = aggregate(bridge.providers, period)['total']
                    assert summary['records']==1397 and summary['tokens']==177400*1397
                    assert abs(summary['cost'] - .102*1397)<1e-8 and cost_note(summary)=='内置价估算'
                dialog.grab().save(str(output/'prices-codex-offline.png'))
                checks.append('仅有三条 Kimi 手动价且目录下载失败，1397 条本机 Codex 记录按输入、缓存和输出计价，合计 142.494 美元')
                dialog.fields['input'].setText('10')
                dialog.save.click()
                wait(lambda: dialog.download.isEnabled() and dialog.current().get('manual') and total().get('builtIn')==0)
                assert abs(total()['cost']-.106*1397)<1e-8
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
                    dialog.restore.click()
                wait(lambda: dialog.download.isEnabled() and dialog.current().get('builtIn') and total().get('builtIn')==1397)
                assert json.loads(manual.read_text('utf8')) == existing and abs(total()['cost']-.102*1397)<1e-8
                checks.append('手动单价覆盖内置价并即时重算，撤销后恢复内置价，三条 Kimi 手动价原样保留')
        finally:
            dialog.close()
            dialog.deleteLater()
            bridge.close()
            if bridge.process.state()!=QProcess.NotRunning:
                assert bridge.process.waitForFinished(5000)
