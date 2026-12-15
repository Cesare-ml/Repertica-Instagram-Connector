"""The app's "Chat" screen. Everything comes from the chat service in the owner's Cloudflare (inbox/): nothing is
kept on the computer. Only the owner's confirmation sends a specific saved reply."""
from __future__ import annotations

import threading

from . import inbox, inbox_setup
from .gui_setup import Job

FILTERS = ('to_reply', 'drafts', 'to_draft', 'reactions', 'clients', 'all', 'ignored')
PAGE = 30


class InboxMixin:
    """``Bridge`` methods for the chats (see gui_bridge.py)."""

    inbox_factory = inbox.InboxClient               # tests: the stand-in for the service
    inbox_job: Job | None = None

    def _inbox(self):
        return inbox.client_for(self.service.store.base, self.inbox_factory)

    def _inbox_state(self) -> dict:
        find = inbox_setup.find_npx
        return {'active': inbox.enabled(self.service.store.base), 'ready': self.service.settings.meta_ready(),
                'node': bool(find(self.which) if self.which else find()),
                'job': self.inbox_job.view() if self.inbox_job else None}

    def do_inbox(self, filter_name: str = 'to_reply', offset: int = 0, channel: str = 'all') -> dict:
        if filter_name not in FILTERS or channel not in ('all', 'instagram', 'messenger'):
            raise ValueError('Elenco sconosciuto')
        state = self._inbox_state()
        if not state['active']:
            return state
        try:
            return {**state, **self._inbox().chats(filter_name, max(int(offset), 0), PAGE, 1, channel)}
        except inbox.InboxError as exc:          # the screen keeps its buttons: update, switch off
            return {**state, 'problem': str(exc)}

    def do_inbox_chat(self, chat_id: str) -> dict:
        return {'chat': self._inbox().chat(str(chat_id))}

    def do_inbox_reply_settings(self, instructions: str, revision: str, review_only: bool) -> dict:
        return self._inbox().reply_settings(instructions, revision, review_only)

    def do_inbox_draft(self, chat_id: str, last_message_id: str, revision: str, draft_id: str, text: str) -> dict:
        return self._inbox().draft(chat_id, last_message_id, revision, draft_id, text)

    def do_inbox_discard(self, chat_id: str, draft_id: str, regenerate: bool = False) -> dict:
        return self._inbox().discard(chat_id, draft_id, regenerate)

    def do_inbox_send_draft(self, chat_id: str, last_message_id: str, revision: str, draft_id: str, text: str) -> dict:
        return self._inbox().send_draft(chat_id, last_message_id, revision, draft_id, text)

    def do_inbox_mark(self, chat_id: str, label: str | None = None, note: str | None = None,
                      handled: bool | None = None) -> dict:
        changes = {name: value for name, value in (('label', label), ('note', note), ('handled', handled))
                   if value is not None}
        return {'chat': self._inbox().mark(str(chat_id), **changes)}

    def do_inbox_refresh(self) -> dict:
        found = self._inbox().sync()
        return {'error': found.get('error')}

    def do_inbox_access(self) -> dict:
        """What the owner copies into the assistant: the address and their access code."""
        base = self.service.store.base
        client = self._inbox()
        config = inbox.read_config(base)
        return {'address': client.url + '/mcp', 'code': config['password'], 'assistants': client.status().get('assistants', 0)}

    def do_inbox_disconnect(self) -> dict:
        return {'assistants': self._inbox().disconnect_assistants().get('assistants', 0)}

    def do_inbox_start(self, on: bool, messenger: dict | None = None) -> dict:
        """Switch the chats on (or update them) or off, in the background; ``inbox_job`` says how it is going."""
        if (self.inbox_job and not self.inbox_job.done) or (self.job and not self.job.done):
            raise ValueError('C\'è già un\'operazione in corso: aspetta che finisca')
        service = self.service
        if messenger is not None and (not on or not isinstance(messenger, dict) or not inbox.enabled(service.store.base)):
            raise ValueError('Attiva prima le chat.')
        job = Job('on' if on else 'off')
        self.inbox_job = job
        run_tool = self._tool_runner(job)

        def answer(question: str) -> str:
            for phrase in (inbox_setup.ON_PHRASE, inbox_setup.OFF_PHRASE):
                if phrase in question:
                    return phrase                    # the button the owner pressed is this confirmation
            return ''

        def work():
            try:
                extra = {'which': self.which} if self.which else {}
                if messenger is not None:
                    extra['messenger'] = messenger
                switch = inbox_setup.switch_on if on else inbox_setup.switch_off
                job.ok = switch(service, say=job.say, ask=answer, run=run_tool, factory=self.inbox_factory, **extra)
            except ValueError as exc:
                job.say(str(exc))
            except Exception as exc:                 # noqa: BLE001 - shown in the window, there is no terminal
                job.say(f'Qualcosa è andato storto ({type(exc).__name__}).')
            finally:
                job.done = True

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.inbox_thread = thread
        return job.view()

    def do_inbox_job(self) -> dict | None:
        return self.inbox_job.view() if self.inbox_job else None
