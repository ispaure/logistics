"""Headless command using the desktop LM profile store and authenticated client."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import sys
from uuid import uuid4

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtNetwork import QNetworkProxy

from ..agent.orchestration import AgentClient
from ..conversations.records import build_request, conversation, message
from ..conversations.storage import Store
from .files import Denied
from .runs import Conflict, Run
from .scope import destination, load_policy, resolve_scope


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse includes unrecognized arguments in its default diagnostic.
        raise Denied('Invalid arguments. See logistics lm --help.')


def options(argv):
    parser = Parser(prog='logistics lm', allow_abbrev=False,
                    description='Delegate a stdin prompt using a saved LM Chat configuration.')
    parser.add_argument('action', choices=('run', 'apply', 'undo'), nargs='?', default='run')
    parser.add_argument('run_id', nargs='?', help='run to apply or undo')
    parser.add_argument('--conversation', metavar='ID', help='copy generation settings from this conversation')
    parser.add_argument('--grant', metavar='NAME', help='use this user-configured delegation grant')
    parser.add_argument('--token-fd', type=int, metavar='FD', help='read a session token from an inherited descriptor')
    args = parser.parse_args(argv)
    if args.action == 'run':
        if args.run_id or args.token_fd is not None and args.token_fd < 3:
            parser.error('')
    elif not args.run_id or args.grant is not None or args.conversation is not None or args.token_fd is not None:
        parser.error('')
    return args


def configuration(store, selected, grant, policy):
    profiles = {item['id']: item for item in store.profiles()}
    target = None
    if grant is not None:
        entry = policy.get('grants', {}).get(grant)
        if not isinstance(entry, dict) or not isinstance(entry.get('profile_id'), str):
            raise Denied('Unknown delegation grant.')
        target = entry['profile_id']
    source = None
    key = selected or store.selected_key()
    if key and (selected or store.path(key).is_file()):
        saved = store.load(key)
        if selected or target is None or target == saved['profile_id']:
            source = saved
    if source is None:
        for saved in store.recent_configurations():
            profile = profiles.get(saved['profile_id'])
            if not profile or not saved['model'].strip() or target and target != profile['id']:
                continue
            if target or destination(profile['base_url'])[1]:
                source = saved
                break
            if source is None:
                source = saved  # resolve_scope will require a remote grant.
    if source is None:
        raise Denied('Save a model and profile in an LM Chat conversation first.')
    profile = profiles.get(source['profile_id'])
    if not profile or not source['model'].strip():
        raise Denied('The saved conversation needs an available profile and model.')
    data = conversation(source['settings'], profile['id'], source['model'])
    return profile, data


@contextmanager
def cancellation():
    stopped = False

    def stop(signum, frame):
        nonlocal stopped
        stopped = True

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield lambda: stopped
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def read_input(stream, limit):
    """Interrupt a blocked pipe immediately, before starting an operation."""
    def interrupt(signum, frame):
        raise KeyboardInterrupt

    previous = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        return stream.read(limit + 1)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def generate(profile, token, payload, tools, context, cancelled):
    client = AgentClient()
    client.http.manager.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
    client.http.pin_localhost = True
    loop = QEventLoop()
    answer, reasoning, terminal = [], [], []
    client.delta.connect(answer.append)
    client.reasoning_delta.connect(reasoning.append)

    def completed(status, error, metadata):
        terminal.extend((status, error, metadata))
        loop.quit()

    client.completed.connect(completed)
    tick = QTimer()
    tick.setInterval(40)
    tick.timeout.connect(lambda: client.cancel() if cancelled() and not client.stopped else None)
    if cancelled():
        return 'cancelled', '', {}, '', ''
    client.start(profile, token, payload, project_tools=tools, context_tokens=context)
    tick.start()
    if not terminal:
        loop.exec()
    tick.stop()
    status, error, metadata = terminal
    if client.http.tool_denied or tools and tools.denied:
        status, error = 'denied', 'The model requested access outside this grant.'
    elif status == 'complete' and tools and tools.conflicts:
        status, error = 'conflict', 'Unresolved edit proposal for ' + ', '.join(sorted(tools.conflicts))
    elif status == 'failed':
        status = 'model_error'
    return status, error, dict(metadata, final_text=client.round_text), ''.join(answer), ''.join(reasoning)


def summary(answer):
    return answer if len(answer) <= 1600 else answer[:1599] + '…'


def dispatch(args, store, run, result, token, cancelled):
    policy = load_policy(store)
    if args.action != 'run':
        run.publish(args.action, policy, result, cancelled)
        return
    profile, data = configuration(store, args.conversation, args.grant, policy)
    scope, tools = resolve_scope(store, profile, args.grant, policy)
    notice = dict(run_id=run.key, model=data['model'], grant=args.grant, **scope)
    if tools:
        notice.update(excluded_paths=tools.filesystem.rules, excluded_patterns=tools.filesystem.patterns)
    preview = json.dumps(notice, ensure_ascii=True)
    if token and contains_secret(notice, token):
        raise Denied('Session credential overlaps the scope description.')
    print(preview, file=sys.stderr, flush=True)  # log-privacy: the delegation protocol's scope notice; it names registered project folders, never session-only content
    if cancelled():
        raise KeyboardInterrupt
    raw = read_input(sys.stdin.buffer, 65536)
    if len(raw) > 65536:
        raise Denied('Prompt exceeds 64 KiB.')
    prompt = raw.decode('utf-8')
    if not prompt.strip():
        raise ValueError('Supply a nonempty UTF-8 prompt on stdin.')
    images = []
    if tools:
        prompt, images = tools.attachments(prompt)
    data['messages'].append(message('user', prompt, images=images))
    specs = tools.specs if tools else []
    payload, _ = build_request(data, tools=specs, project_name=tools.name if tools else None)
    if tools and scope['edit']:
        # Advertise the exact editable names to the model even in named-only mode.
        payload['messages'][0]['content'] += '\nApproved edit targets: ' + json.dumps(scope['edit'])
    if token and contains_secret(payload, token):
        raise Denied('Session credential overlaps the request content.')
    run.create()
    status, error, metadata, answer, reasoning = generate(
        profile, token, payload, tools if specs else None, data['settings']['context_tokens'], cancelled)
    usage = metadata.get('usage')
    usage = ({k: usage[k] for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')
              if type(usage.get(k)) is int and usage[k] >= 0} if isinstance(usage, dict) else {})
    changes = list(tools.proposals.values()) if tools and status == 'complete' else []
    transcript = dict(scope=scope, request=payload, response=answer, reasoning=reasoning, status=status, error=error,
                      tool_steps=metadata.get('tool_steps', []), usage=usage)
    if token and contains_secret([transcript, changes, error], token):
        raise Denied('Session credential appeared in run content. The content was discarded.')
    run.save('transcript.json', transcript)
    result.update(run.finish(args.grant, scope, changes))
    result.update(status='preview' if changes else status,
                  result=summary(error or metadata.get('final_text') or answer), usage=usage or None)


def contains_secret(value, token):
    if isinstance(value, str):
        return token in value
    if isinstance(value, (tuple, list)):
        return any(contains_secret(item, token) for item in value)
    if isinstance(value, dict):
        return any(token in key or contains_secret(item, token) for key, item in value.items())
    return False


def main(argv=None):
    result = dict(run_id=uuid4().hex, status='error', result='', changed_paths=[], diff_ref=None, usage=None)
    token = ''
    try:
        args = options(argv)
        if args.token_fd is not None:
            with os.fdopen(os.dup(args.token_fd), 'rb') as stream:
                raw = read_input(stream, 8192)
            if len(raw) > 8192:
                raise Denied('Session token exceeds the input limit.')
            token = raw.rstrip(b'\r\n').decode('ascii')
            if any(not 32 <= ord(c) <= 126 for c in token):
                raise Denied('Invalid session token.')
        from feature_registry.settings import settings_store
        settings_store(Path(__file__).resolve().parents[1] / 'config' / 'config.ini')
        app = QCoreApplication.instance() or QCoreApplication(['logistics'])
        store = Store()
        run = Run(store, args.run_id or result['run_id'])
        result['run_id'] = run.key
        with cancellation() as cancelled:
            dispatch(args, store, run, result, token, cancelled)
    except Denied as error:
        result.update(status='denied', result=str(error))
    except Conflict as error:
        result.update(status='conflict', result=str(error))
    except KeyboardInterrupt:
        result.update(status='cancelled', result='Cancelled.')
    except (OSError, TypeError, KeyError, ValueError, RuntimeError):
        result.update(status='error', result='Check the saved configuration, input, and private run storage.')
    if result['changed_paths'] and result['status'] not in ('applied', 'undone'):
        result['status'] = 'partial_write'
    if token and contains_secret(result, token):
        result.update(result='Session credential withheld.', changed_paths=[], diff_ref=None)
        result.pop('proposed_paths', None)
    print(json.dumps(result, ensure_ascii=True), flush=True)  # log-privacy: the delegation protocol's reply to its caller, not a log
    if result['status'] == 'cancelled':
        return 130
    return 0 if result['status'] in ('complete', 'preview', 'applied', 'undone') else 1
