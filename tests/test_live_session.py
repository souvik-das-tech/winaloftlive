"""The conversation, without a network: messages in, messages and steps out."""

import asyncio

import numpy as np
from PIL import Image

from winaloftlive.live.screen import Frame
from winaloftlive.live.session import LiveSession


class FakeCamera:
    def __init__(self):
        self.shots = 0
        self.frozen = False

    def grab(self):
        self.shots += 1
        tiles = np.full((54, 96), self.shots * 10, dtype=np.float32)
        return Frame(b"jpeg", (0, 0, 100, 100), tiles)

    settled = grab

    def after_click(self, before):
        return before if self.frozen else self.grab()


class FakeActions:
    def __init__(self, output="Done."):
        self.calls = []
        self.output = output
        self.hold = None
        self.quick_reply = "Scrolled down."
        self.commands = []
        self.quiet = False

    def had_no_effect(self):
        return self.quiet

    async def run(self, name, args, frame, stop):
        self.calls.append((name, args))
        if self.hold:
            await self.hold.wait()
        return self.output

    async def quick(self, command, stop):
        self.commands.append(command)
        if self.hold:
            await self.hold.wait()
        return self.quick_reply


class FakeBar:
    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        return lambda *args: self.log.append((name, *args))

    def replies(self):
        return [entry[1] for entry in self.log if entry[0] == "on_reply" and entry[2]]


class Offline(LiveSession):
    """A session that is always connected and keeps what it sends."""

    def __init__(self, actions):
        self.bar = FakeBar()
        self.sent = []
        super().__init__(
            key="k", model="m", actions=actions, tools=[], camera=FakeCamera(), listener=self.bar
        )

    async def _open(self):
        self._ready.set()

    async def _send(self, message):
        self.sent.append(message)

    async def get(self, **message):
        await self._receive(message)
        for _ in range(3):
            await asyncio.sleep(0.02)

    def turns(self):
        return [m["clientContent"]["turns"][0]["parts"][1]["text"] for m in self.sent
                if "clientContent" in m]

    def outputs(self):
        return [r["response"]["output"] for m in self.sent if "toolResponse" in m
                for r in m["toolResponse"]["functionResponses"]]


def call(number, name="Click", **args):
    return {"functionCalls": [{"id": str(number), "name": name, "args": args}]}


async def test_typed_request_runs_a_step_and_answers():
    actions = FakeActions()
    session = Offline(actions)
    await session.ask("press save")
    await session.get(toolCall=call(1, x=1, y=2))
    await session.get(serverContent={"turnComplete": True})
    assert session.bar.replies() == []
    await session.get(serverContent={"outputTranscription": {"text": "Saved."}})
    await session.get(serverContent={"turnComplete": True})
    assert actions.calls == [("Click", {"x": 1, "y": 2})]
    assert session.outputs() == ["Done."]
    assert len(session.turns()) == 2
    assert session.bar.replies() == ["Saved."]


async def test_nothing_runs_without_a_request():
    actions = FakeActions()
    session = Offline(actions)
    await session.get(toolCall=call(1))
    assert actions.calls == []


async def test_the_same_call_never_runs_twice():
    actions = FakeActions()
    session = Offline(actions)
    await session.ask("go")
    await session.get(toolCall=call(1))
    await session.get(toolCall=call(1))
    assert len(actions.calls) == 1


async def test_a_call_during_a_step_is_turned_down():
    actions = FakeActions()
    actions.hold = asyncio.Event()
    session = Offline(actions)
    await session.ask("go")
    await session.get(toolCall=call(1))
    await session.get(toolCall=call(2))
    assert len(actions.calls) == 1
    assert session.outputs()[0].startswith("Not done")


async def test_later_calls_do_not_run_after_a_failure():
    actions = FakeActions("Error: gone")
    session = Offline(actions)
    await session.ask("go")
    calls = call(1)["functionCalls"] + call(2)["functionCalls"]
    await session.get(toolCall={"functionCalls": calls})
    assert len(actions.calls) == 1
    assert session.outputs() == ["Error: gone", "Not done: an earlier step failed."]


async def test_stop_ends_the_running_step():
    actions = FakeActions()
    actions.hold = asyncio.Event()
    session = Offline(actions)
    await session.ask("go")
    await session.get(toolCall=call(1))
    turn = session._turn
    await session.stop()
    assert turn.stop.is_set()
    assert session._turn is None
    assert session.outputs() == []


async def busy_listening():
    actions = FakeActions()
    actions.hold = asyncio.Event()
    session = Offline(actions)
    session.listening = True
    await session.get(serverContent={"inputTranscription": {"text": "fill the form"}})
    await session.get(toolCall=call(1))
    return session, actions


async def test_a_noise_does_not_stop_the_work():
    session, actions = await busy_listening()
    await session.get(voiceActivity={"type": "ACTIVITY_START"})
    await session.get(serverContent={"interrupted": True})
    await session.get(voiceActivity={"type": "ACTIVITY_END"})
    actions.hold.set()
    await session.get()
    assert session.outputs() == ["Done."]
    assert len(session.turns()) == 1


async def test_new_words_stop_the_work_and_close_the_open_call():
    session, _ = await busy_listening()
    old = session._turn
    await session.get(voiceActivity={"type": "ACTIVITY_START"})
    await session.get(serverContent={"inputTranscription": {"text": "no, wait"}})
    assert old.stop.is_set()
    assert session._turn.heard == "no, wait"
    assert session.outputs()[0].startswith("Stopped halfway")


async def test_a_call_before_the_transcript_still_runs():
    actions = FakeActions()
    session = Offline(actions)
    session.listening = True
    await session.get(voiceActivity={"type": "ACTIVITY_START"})
    await session.get(voiceActivity={"type": "ACTIVITY_END"})
    await session.get(toolCall=call(1))
    assert len(actions.calls) == 1


async def test_a_noise_alone_gets_no_answer():
    session = Offline(FakeActions())
    session.listening = True
    await session.get(voiceActivity={"type": "ACTIVITY_START"})
    await session.get(voiceActivity={"type": "ACTIVITY_END"})
    await session.get(serverContent={"turnComplete": True})
    assert session._turn is None
    assert session.bar.replies() == [] and session.turns() == []


async def test_a_lost_answer_is_asked_for_again():
    session = Offline(FakeActions())
    await session.ask("go")
    await session.get(serverContent={"turnComplete": True})
    assert session.turns() == ["go", "go"]
    assert session.bar.replies() == []


async def test_speech_starts_a_request_only_while_listening():
    session = Offline(FakeActions())
    heard = {"inputTranscription": {"text": "hello"}}
    await session.get(serverContent=heard)
    assert session._turn is None
    session.listening = True
    await session.get(serverContent=heard)
    assert session._turn.heard == "hello"


async def answered_aloud():
    session, actions = await busy_with_question()
    await session.get(serverContent={"inputTranscription": {"text": "No."}})
    return session, actions


async def busy_with_question():
    actions = FakeActions()
    actions.hold = asyncio.Event()
    session = Offline(actions)
    session.listening = True
    await session.ask("delete it")
    await session.get(toolCall=call(1))
    await session.get(serverContent={"turnComplete": True})
    session.words = []
    session.take_words = session.words.append
    return session, actions


async def test_words_during_a_question_answer_it_and_keep_the_work():
    session, actions = await answered_aloud()
    assert session.words == ["No."]
    assert session._turn.asked == "delete it"
    assert not session._turn.stop.is_set()


async def test_what_gemini_says_to_a_spoken_answer_is_not_the_reply():
    session, actions = await answered_aloud()
    await session.get(serverContent={"outputTranscription": {"text": "Did you mean"}})
    session.take_words = None
    actions.hold.set()
    await asyncio.sleep(0.05)
    await session.get(serverContent={"outputTranscription": {"text": " something"}})
    await session.get(serverContent={"interrupted": True})
    await session.get(serverContent={"turnComplete": True})
    assert session.bar.replies() == []
    await session.get(serverContent={"outputTranscription": {"text": "Not deleted."}})
    await session.get(serverContent={"turnComplete": True})
    assert session.bar.replies() == ["Not deleted."]


async def test_a_message_that_was_cut_off_may_never_end():
    session, actions = await answered_aloud()
    await session.get(serverContent={"outputTranscription": {"text": "Did you mean"}})
    session.take_words = None
    actions.hold.set()
    await asyncio.sleep(0.05)
    await session.get(serverContent={"interrupted": True})
    await session.get(serverContent={"outputTranscription": {"text": "Not deleted."}})
    await session.get(serverContent={"turnComplete": True})
    assert session.bar.replies() == ["Not deleted."]


async def test_notes_to_itself_are_left_out_of_the_reply():
    session = Offline(FakeActions())
    await session.ask("hi")
    await session.get(serverContent={"outputTranscription": {"text": "Hello._thought\nI should"}})
    await session.get(serverContent={"turnComplete": True})
    assert session.bar.replies() == ["Hello."]


async def two_calls(output="Clicked.", frozen=True, first="Click", **args):
    actions = FakeActions(output)
    session = Offline(actions)
    session._camera.frozen = frozen
    await session.ask("go")
    calls = call(1, first, **args)["functionCalls"] + call(2, "Type", text="hi")["functionCalls"]
    await session.get(toolCall={"functionCalls": calls})
    return session, actions


async def test_steps_after_a_click_without_effect_are_not_done():
    session, actions = await two_calls()
    assert len(actions.calls) == 1
    first, second = session.outputs()
    assert first.startswith("Clicked. Nothing visible changed")
    assert second.startswith("Not done: nothing changed")


async def test_steps_go_on_after_a_click_that_worked():
    for how in (
        {"frozen": False},
        {"output": "Clicked. It is now focused."},
        {"first": "BackgroundClick", "x": 1, "y": 1, "window_name": "Covered"},
        {"first": "Shortcut", "shortcut": "ctrl+c"},
    ):
        _, actions = await two_calls(**how)
        assert len(actions.calls) == 2, how


async def test_a_simple_command_does_not_go_to_gemini():
    actions = FakeActions()
    session = Offline(actions)
    await session.ask("scroll down")
    assert session.bar.replies() == ["Scrolled down."]
    assert session.sent == [] and session._turn is None


async def test_gemini_gets_what_cannot_be_done_here():
    actions = FakeActions()
    actions.quick_reply = None
    session = Offline(actions)
    await session.ask("open chrome")
    assert len(actions.commands) == 1
    assert session.turns() == ["open chrome"]


async def test_stop_ends_a_simple_command():
    actions = FakeActions()
    actions.hold = asyncio.Event()
    session = Offline(actions)
    task = asyncio.create_task(session.ask("open chrome"))
    await asyncio.sleep(0.02)
    turn = session._turn
    await session.stop()
    await asyncio.wait({task})
    assert turn.stop.is_set()
    assert session.bar.replies() == [] and session.sent == []


def test_the_pause_that_ends_a_request_stays_in_a_sensible_range():
    for wanted, used in ((500, 500), (0, 200), (99_999, 3000)):
        session = LiveSession(key="k", model="m", actions=None, tools=[], camera=None,
                              listener=None, silence_ms=wanted)
        config = session._setup()["setup"]["realtimeInputConfig"]
        assert config == {"automaticActivityDetection": {"silenceDurationMs": used}}


def level(message):
    picture = message["clientContent"]["turns"][0]["parts"][0]
    return picture.get("mediaResolution", {}).get("level")


def pictures(session):
    return [message for message in session.sent if "clientContent" in message]


async def test_steps_of_one_message_that_arrive_late_still_run():
    actions = FakeActions()
    actions.hold = asyncio.Event()
    session = Offline(actions)
    await session.ask("fill it in")
    await session.get(toolCall=call(1, "Type", text="a"))
    await session.get(toolCall=call(2, "Shortcut", shortcut="tab"))
    actions.hold.set()
    await session.get()
    assert [name for name, _ in actions.calls] == ["Type", "Shortcut"]
    assert session.outputs() == ["Done.", "Done."]


async def test_a_step_of_a_later_message_does_not_join():
    actions = FakeActions()
    actions.hold = asyncio.Event()
    session = Offline(actions)
    await session.ask("go")
    await session.get(toolCall=call(1, "Type", text="a"))
    await session.get(serverContent={"turnComplete": True})
    await session.get(toolCall=call(2, "Type", text="b"))
    assert session.outputs()[0].startswith("Not done")


async def test_a_step_that_joined_does_not_run_after_a_failure():
    actions = FakeActions("Error: gone")
    actions.hold = asyncio.Event()
    session = Offline(actions)
    await session.ask("go")
    await session.get(toolCall=call(1))
    await session.get(toolCall=call(2, "Type", text="b"))
    actions.hold.set()
    await session.get()
    assert len(actions.calls) == 1
    assert session.outputs() == ["Error: gone", "Not done: an earlier step failed."]


async def test_pictures_are_sharp_only_where_it_matters():
    for output, expected in (("Done.", "MEDIUM"), ("Error: gone", "HIGH")):
        session = Offline(FakeActions(output))
        await session.ask("go")
        await session.get(toolCall=call(1, "Type", text="a"))
        levels = [level(message) for message in pictures(session)]
        assert levels == ["MEDIA_RESOLUTION_HIGH", f"MEDIA_RESOLUTION_{expected}"]


async def test_exactly_the_same_picture_is_not_sent_again():
    session = Offline(FakeActions())
    tiles = np.zeros((54, 96), dtype=np.float32)
    frame = Frame(b"", (0, 0, 10, 10), tiles, image=Image.new("RGB", (10, 10)))
    session._camera.grab = session._camera.settled = lambda: frame
    await session.ask("go")
    await session.get(toolCall=call(1, "Type", text="a"))
    (part,) = pictures(session)[-1]["clientContent"]["turns"][0]["parts"]
    assert part["text"].startswith("The screen is exactly as in the last picture")


async def spoken(text, *args, **kwargs):
    session = Offline(FakeActions())
    session.listening = True
    await session.get(serverContent={"inputTranscription": {"text": text}})
    session._turn.heard_at -= 1
    await session.get(toolCall=call(1, *args, **kwargs))
    return session


async def test_a_simple_spoken_command_is_done_after_its_step():
    session = await spoken("Scroll down.", "Scroll", x=1, y=1, direction="down")
    assert session.bar.replies() == ["Scrolled down."]
    assert pictures(session) == []
    # The end of that message is still to come. It must not close the next request.
    await session.get(serverContent={"inputTranscription": {"text": "what is this"}})
    await session.get(serverContent={"turnComplete": True})
    assert session._turn is not None and session._turn.lost == 0


async def test_a_longer_spoken_request_goes_on_after_its_first_step():
    session = await spoken("scroll down to the comments", "Scroll", x=1, y=1)
    assert session._turn is not None
    assert len(pictures(session)) == 1


async def test_the_live_picture_gets_sharp_when_somebody_speaks():
    session = Offline(FakeActions())
    tiles = np.zeros((54, 96), dtype=np.float32)
    session._camera.grab = lambda: Frame(b"jpeg", (0, 0, 10, 10), tiles)
    session._ws = object()
    session.listening = True
    session._stream()
    await asyncio.sleep(0.05)
    session._sound_began()
    await asyncio.sleep(0.1)
    session._streamer.cancel()
    levels = [message["realtimeInput"]["mediaResolution"]["level"] for message in session.sent]
    assert levels == ["MEDIA_RESOLUTION_MEDIUM", "MEDIA_RESOLUTION_HIGH"]


async def test_a_click_that_the_app_ignored_may_be_done_again():
    for quiet in (True, False):
        actions = FakeActions("Clicked.")
        actions.quiet = quiet
        session = Offline(actions)
        session._camera.frozen = True
        await session.ask("go")
        await session.get(toolCall=call(1, x=1, y=1))
        assert ("real mouse" in session.outputs()[0]) is quiet
        assert level(pictures(session)[-1]) == "MEDIA_RESOLUTION_HIGH"
