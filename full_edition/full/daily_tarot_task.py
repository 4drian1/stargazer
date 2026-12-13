"""Daily entertainment, independent from trading patrols and selection models."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
from threading import Event,Thread
import yaml

ZONE=timezone(timedelta(hours=8))
_WORKER=None


def config_file():
    from rules_lab.paths import ROOT
    return ROOT.parents[1]/'stargazer_desktop/dist/config.yaml'


def production_owns():
    file=Path(os.environ.get('STARGAZER_TRIAL_PRODUCTION_CONFIG') or 'D:/stargazer/stargazer_desktop/dist/config.yaml')
    try:
        push=(yaml.safe_load(file.read_text(encoding='utf-8')) or {}).get('push') or {}
        return bool(push.get('enabled',True) and (push.get('daily_tarot') or {}).get('enabled',True))
    except FileNotFoundError:
        return False


def compose(cfg, now, *, timeout=8, llm_fn=None):
    import daily_tarot_v1 as original
    now=now.astimezone(ZONE).replace(tzinfo=None)
    local=deepcopy(cfg)
    local.setdefault('push',{}).setdefault('daily_tarot',{})['use_llm']=False
    fallback=original.compose_daily_tarot(local,now)
    if not ((cfg.get('push') or {}).get('daily_tarot') or {}).get('use_llm',True):
        return fallback
    done=Event()
    result=[]
    def generate():
        try:
            result.append(original.compose_daily_tarot(cfg,now,llm_fn=llm_fn))
        except Exception:
            pass
        finally:
            done.set()
    Thread(target=generate,name='daily-tarot-language',daemon=True).start()
    done.wait(timeout)
    return result[0] if result else fallback


def tick(now=None, *, config=None, sender=None, composer=None, owner_check=production_owns):
    from full import notification_journal as journal
    from full.push_config import load,send_summary
    now=now or datetime.now(ZONE)
    if now.tzinfo is None:
        raise ValueError('Daily tarot needs an aware Beijing timestamp')
    now=now.astimezone(ZONE)
    cfg=config if config is not None else yaml.safe_load(config_file().read_text(encoding='utf-8'))
    tc=(cfg.get('push') or {}).get('daily_tarot') or {}
    if not tc.get('enabled',True) or now.weekday()>=5 or now.strftime('%H:%M')!=tc.get('time','09:00'):
        return 'NOT_DUE'
    if owner_check():
        return 'PRODUCTION_OWNER'
    channel=load()
    if channel['channel']=='none':
        return 'CHANNEL_NONE'
    if not journal.is_daily_owner(str(config_file())):
        return 'OTHER_VERSION_OWNER'
    key='daily_tarot:'+now.strftime('%Y-%m-%d')
    if not journal.claim(key,now.isoformat(),retry_failed=True):
        return journal.status(key)
    try:
        text=(composer or compose)(cfg,now)
        result=(sender or send_summary)('今日塔罗 · '+now.strftime('%m-%d'),text,cfg=channel,include_heading=False)
        state='SENT' if result.get('ok') else 'UNKNOWN' if result.get('unknown') else 'FAILED'
    except Exception:
        state='UNKNOWN'
    journal.finish(key,state,now.isoformat())
    return state


def start():
    global _WORKER
    if _WORKER and _WORKER.is_alive():
        return
    from full.notification_journal import set_daily_owner
    set_daily_owner(str(config_file()))
    def follow():
        while True:
            try:
                tick()
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Daily tarot task failed')
            Event().wait(15)
    _WORKER=Thread(target=follow,name='daily-tarot-schedule',daemon=True)
    _WORKER.start()
