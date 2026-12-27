"""Inject transcribed voice text directly into the active Codex or Antigravity chat input box on macOS."""
from dataclasses import dataclass
import json, os, subprocess, sys, threading
from pathlib import Path
from wire import AGENT_ANTIGRAVITY, AGENT_CODEX

_BUILD_LOCK = threading.Lock()

HOST_DIR = Path(__file__).resolve().parent


def _resolve_bundled_host_path(*rel_parts: str) -> Path:
    """Resolve bundled helper/source across PyInstaller frozen bundles (`sys._MEIPASS`) and source checkouts."""
    meipass = getattr(sys, '_MEIPASS', None)
    candidates: list[Path] = []
    if meipass:
        mp = Path(meipass)
        candidates.append(mp.joinpath('host', *rel_parts))
        candidates.append(mp.joinpath(*rel_parts))
    candidates.append(HOST_DIR.joinpath(*rel_parts))
    candidates.append(HOST_DIR.joinpath('host', *rel_parts))
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0]


SWIFT_SRC = _resolve_bundled_host_path('macos_injector.swift')
HELPER_BIN = _resolve_bundled_host_path('bin', 'voport-injector')

AGENT_TARGETS = {
    AGENT_CODEX: (
        'Codex',
        os.environ.get('VOPORT_CODEX_BUNDLE_ID') or os.environ.get('PASSPORT_CODEX_BUNDLE_ID', 'com.openai.codex'),
    ),
    AGENT_ANTIGRAVITY: (
        'Antigravity',
        os.environ.get('VOPORT_ANTIGRAVITY_BUNDLE_ID') or os.environ.get('PASSPORT_ANTIGRAVITY_BUNDLE_ID', 'com.google.antigravity'),
    ),
}


class ChatInjectionError(RuntimeError):
    def __init__(self, message, code='error', copied_to_clipboard=False):
        super().__init__(message)
        self.code = code
        self.copied_to_clipboard = copied_to_clipboard


class PermissionRequiredError(ChatInjectionError):
    pass


class TargetAppNotRunningError(ChatInjectionError):
    pass


@dataclass
class InjectionResult:
    agent: int
    agent_name: str
    bundle_id: str
    app_name: str
    focus_strategy: str
    focused_role: str = ''
    focused_label: str = ''
    paste_verified: bool = False
    window_title: str = ''


def copy_to_clipboard(text):
    try:
        subprocess.run(['pbcopy'], input=text, text=True, check=True, timeout=5)
        return True
    except Exception:
        return False


def ensure_helper_built(helper_bin=HELPER_BIN, swift_src=SWIFT_SRC):
    helper_bin = Path(helper_bin)
    swift_src = Path(swift_src)

    def _needs_build():
        return (
            not helper_bin.is_file()
            or (swift_src.is_file() and swift_src.stat().st_mtime > helper_bin.stat().st_mtime)
        )

    if not _needs_build():
        return helper_bin

    # Serialize builds across threads and processes to prevent parallel swiftc storms
    with _BUILD_LOCK:
        if not _needs_build():
            return helper_bin
        if not swift_src.is_file():
            raise ChatInjectionError(f'Injector source missing: {swift_src}', code='missing_helper')
        helper_bin.parent.mkdir(parents=True, exist_ok=True)
        lock_file = None
        try:
            import fcntl  # POSIX-only
            lock_path = helper_bin.with_suffix('.build.lock')
            lock_file = open(lock_path, 'w')
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            if not _needs_build():
                return helper_bin
        except ImportError:
            pass
        tmp_bin = helper_bin.with_suffix(f'.tmp.{os.getpid()}')
        try:
            p = subprocess.run(
                ['swiftc', '-O', str(swift_src), '-o', str(tmp_bin)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=90,
            )
            if p.returncode != 0:
                err = (p.stderr or p.stdout or 'swiftc failed').strip().splitlines()[-1]
                raise ChatInjectionError(f'编译 macOS 输入助手失败：{err}', code='build_failed')
            os.replace(str(tmp_bin), str(helper_bin))
            return helper_bin
        finally:
            try:
                if tmp_bin.exists():
                    tmp_bin.unlink()
            except OSError:
                pass
            if lock_file is not None:
                try:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                    lock_file.close()
                except Exception:
                    pass


class MacChatInjector:
    def __init__(self, helper_bin=HELPER_BIN, swift_src=SWIFT_SRC, runner=subprocess.run):
        self.helper_bin = Path(helper_bin)
        self.swift_src = Path(swift_src)
        self.runner = runner

    def _run_helper(self, args, stdin_text=None, timeout=15):
        bin_path = ensure_helper_built(self.helper_bin, self.swift_src)
        cmd = [str(bin_path), *args]
        proc = self.runner(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        raw = (proc.stdout or '').strip()
        payload = None
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if line.startswith('{') and line.endswith('}'):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        if payload is None:
            detail = (proc.stderr or raw or f'exit {proc.returncode}').strip()
            raise ChatInjectionError(f'输入助手异常：{detail}', code='helper_error')
        return payload

    def check_permission(self, prompt=False):
        args = ['--check-permission']
        if prompt:
            args.append('--prompt')
        payload = self._run_helper(args, timeout=10)
        return bool(payload.get('trusted'))

    def inspect(self, agent):
        if agent not in AGENT_TARGETS:
            raise ChatInjectionError(f'未知 Agent: {agent}', code='unknown_agent')
        _, bundle_id = AGENT_TARGETS[agent]
        return self._run_helper(['--inspect', '--bundle-id', bundle_id], timeout=15)

    def inject(self, agent, text, auto_send=False, prompt_permission=False):
        if agent not in AGENT_TARGETS:
            raise ChatInjectionError(f'未知 Agent: {agent}', code='unknown_agent')
        agent_name, bundle_id = AGENT_TARGETS[agent]
        return self.inject_target(
            bundle_id=bundle_id,
            agent_name=agent_name,
            text=text,
            auto_send=auto_send,
            prompt_permission=prompt_permission,
            agent_id=agent,
        )

    def inject_target(
        self,
        bundle_id,
        agent_name,
        text,
        auto_send=False,
        prompt_permission=False,
        agent_id=-1,
        window_title=None,
        require_window_match=False,
        session_id=None,
        skills=None,
        interrupt_first=False,
        new_session=False,
        strict_project_new_session=False,
        require_idle=False,
        deeplink_url=None,
        project_hint=None,
        submit_shortcut=None,
    ):
        clean = (text or '').strip()
        skill_tokens = [str(s).strip() for s in (skills or []) if str(s).strip()]
        if not clean and not skill_tokens:
            raise ChatInjectionError('没有识别到有效文字', code='empty_text')

        args = ['--bundle-id', bundle_id, '--stdin']
        if skill_tokens:
            args.extend(['--skills', ','.join(skill_tokens)])
        if auto_send:
            args.append('--auto-send')
        if submit_shortcut:
            args.extend(['--submit-shortcut', str(submit_shortcut)])
        if interrupt_first:
            args.append('--interrupt-first')
        if new_session:
            args.append('--new-session')
        if strict_project_new_session:
            args.append('--strict-project-new-session')
        if require_idle:
            args.append('--require-idle')
        if prompt_permission:
            args.append('--prompt')
        if session_id:
            args.extend(['--session-id', str(session_id)])
        if deeplink_url:
            args.extend(['--deeplink', str(deeplink_url)])
        if project_hint:
            args.extend(['--project', str(project_hint)])
        if window_title:
            args.extend(['--window-title', str(window_title)])
        if require_window_match:
            args.append('--require-window-match')

        payload = self._run_helper(args, stdin_text=clean, timeout=22)
        if payload.get('ok'):
            return InjectionResult(
                agent=agent_id,
                agent_name=agent_name,
                bundle_id=bundle_id,
                app_name=payload.get('appName') or agent_name,
                focus_strategy=payload.get('focusStrategy') or 'unknown',
                focused_role=payload.get('focusedRole') or '',
                focused_label=payload.get('focusedLabel') or '',
                paste_verified=bool(payload.get('pasteVerified')),
                window_title=payload.get('windowTitle') or '',
            )

        code = payload.get('code') or 'error'
        if code in (
            'window_not_matched',
            'session_not_found_in_sidebar',
            'session_switch_unverified',
            'window_not_found',
            'project_new_session_not_found',
            'target_session_busy',
        ):
            raise ChatInjectionError(
                payload.get('message') or f'未找到匹配的 {agent_name} 桌面会话',
                code=code,
                copied_to_clipboard=False,
            )
        copied = copy_to_clipboard(clean)
        if code == 'permission_required':
            raise PermissionRequiredError(
                f'缺少 macOS 辅助功能权限，无法自动输入到 {agent_name} 聊天框。'
                + ('文字已复制到剪贴板，请直接按 Cmd+V 粘贴。' if copied else ''),
                code=code,
                copied_to_clipboard=copied,
            )
        if code == 'app_not_running':
            raise TargetAppNotRunningError(
                f'{agent_name} 桌面应用未运行（{bundle_id}）。'
                + ('文字已复制到剪贴板。' if copied else ''),
                code=code,
                copied_to_clipboard=copied,
            )
        msg = payload.get('message') or f'输入到 {agent_name} 失败'
        raise ChatInjectionError(
            msg + ('（文字已复制到剪贴板）' if copied else ''),
            code=code,
            copied_to_clipboard=copied,
        )

    def inspect_prompt(self, bundle_id):
        try:
            return self._run_helper(['--inspect-prompt', '--bundle-id', bundle_id], timeout=6)
        except Exception as exc:
            return {'ok': False, 'found': False, 'message': str(exc)}

    def respond_prompt(self, bundle_id, action='select', option_indices=None, option_label='', answers=None):
        args = ['--respond-prompt', '--bundle-id', bundle_id, '--respond-action', str(action or 'select')]
        if option_indices:
            args.extend(['--option-indices', ','.join(str(int(i)) for i in option_indices)])
        if option_label:
            args.extend(['--option-label', str(option_label)])
        if answers:
            args.extend(['--answers-json', json.dumps(answers, ensure_ascii=False)])
        return self._run_helper(args, timeout=16)

    def inspect_composer(self, bundle_id):
        try:
            return self._run_helper(['--inspect-composer', '--bundle-id', bundle_id], timeout=6)
        except Exception as exc:
            return {
                'ok': False,
                'currentModel': '',
                'hasModelPicker': False,
                'isBusy': False,
                'canSteerNow': False,
                'queuedMessages': [],
                'message': str(exc),
            }

    def list_models(self, bundle_id):
        try:
            return self._run_helper(['--list-models', '--bundle-id', bundle_id], timeout=12)
        except Exception as exc:
            return {'ok': False, 'currentModel': '', 'models': [], 'message': str(exc)}

    def switch_model(self, bundle_id, model_name):
        return self._run_helper(
            ['--switch-model', '--bundle-id', bundle_id, '--model-name', str(model_name or '')],
            timeout=14,
        )

    def stop_generation(self, bundle_id, session_id='', session_title=''):
        args = ['--stop-generation', '--bundle-id', bundle_id]
        if session_id:
            args.extend(['--session-id', str(session_id)])
        if session_title:
            args.extend(['--session-title', str(session_title)])
        return self._run_helper(args, timeout=12)

    def steer_queued(self, bundle_id):
        return self._run_helper(['--steer-queued', '--bundle-id', bundle_id], timeout=10)

    def click_retry(self, bundle_id, session_id='', session_title=''):
        args = ['--click-retry', '--bundle-id', bundle_id]
        if session_id:
            args.extend(['--session-id', str(session_id)])
        if session_title:
            args.extend(['--session-title', str(session_title)])
        return self._run_helper(args, timeout=12)

    def submit(self, agent, prompt_permission=False):
        if agent not in AGENT_TARGETS:
            raise ChatInjectionError(f'未知 Agent: {agent}', code='unknown_agent')
        agent_name, bundle_id = AGENT_TARGETS[agent]
        return self.submit_target(
            bundle_id=bundle_id,
            agent_name=agent_name,
            prompt_permission=prompt_permission,
            agent_id=agent,
        )

    def submit_target(self, bundle_id, agent_name, prompt_permission=False, agent_id=-1):
        args = ['--bundle-id', bundle_id, '--submit-only']
        if prompt_permission:
            args.append('--prompt')

        payload = self._run_helper(args, timeout=15)
        if payload.get('ok'):
            return InjectionResult(
                agent=agent_id,
                agent_name=agent_name,
                bundle_id=bundle_id,
                app_name=payload.get('appName') or agent_name,
                focus_strategy=payload.get('focusStrategy') or 'unknown',
                focused_role=payload.get('focusedRole') or '',
                focused_label=payload.get('focusedLabel') or '',
                paste_verified=bool(payload.get('pasteVerified')),
            )

        code = payload.get('code') or 'error'
        if code == 'permission_required':
            raise PermissionRequiredError(
                f'缺少 macOS 辅助功能权限，无法触发 {agent_name} 发送。',
                code=code,
            )
        if code == 'app_not_running':
            raise TargetAppNotRunningError(
                f'{agent_name} 桌面应用未运行（{bundle_id}）。',
                code=code,
            )
        msg = payload.get('message') or f'触发 {agent_name} 发送失败'
        raise ChatInjectionError(msg, code=code)


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description='Test or inspect macOS chat-box injector')
    p.add_argument('--check', action='store_true', help='Check Accessibility permission')
    p.add_argument('--prompt', action='store_true', help='Prompt macOS Accessibility permission dialog')
    p.add_argument('--inspect', choices=['codex', 'antigravity'], help='Inspect AX chat-box candidates')
    p.add_argument('--send', choices=['codex', 'antigravity'], help='Inject test text into target app')
    p.add_argument('--submit', choices=['codex', 'antigravity'], help='Press Enter in target app chat box')
    p.add_argument('--text', default='VoPort 语音输入测试', help='Text for --send')
    p.add_argument('--auto-send', action='store_true', help='Press Enter after inserting text')
    a = p.parse_args()

    inj = MacChatInjector()
    if a.check:
        print(json.dumps({'trusted': inj.check_permission(prompt=a.prompt)}, ensure_ascii=False))
    elif a.inspect:
        ag = AGENT_CODEX if a.inspect == 'codex' else AGENT_ANTIGRAVITY
        print(json.dumps(inj.inspect(ag), ensure_ascii=False, indent=2))
    elif a.submit:
        ag = AGENT_CODEX if a.submit == 'codex' else AGENT_ANTIGRAVITY
        res = inj.submit(ag, prompt_permission=a.prompt)
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
    elif a.send:
        ag = AGENT_CODEX if a.send == 'codex' else AGENT_ANTIGRAVITY
        res = inj.inject(ag, a.text, auto_send=a.auto_send, prompt_permission=a.prompt)
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
    else:
        p.print_help()
