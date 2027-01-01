"""tfa-mark-cold against a fake amplifier."""
from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

_loader = importlib.machinery.SourceFileLoader("tfa_mark_cold", str(Path(__file__).parents[1] / "tfa-mark-cold"))
_spec = importlib.util.spec_from_loader("tfa_mark_cold", _loader)
tmc = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_loader.exec_module(tmc)


class Watch:
    """The amplifier's registers; clocked while a stream runs."""

    def __init__(self, streaming: bool, clock: bool = True) -> None:
        self.regs = {tmc.STATUS: 0, tmc.CF_CONTROLS: 0x0002}
        self.running, self.clock = streaming, clock
        self.writes: list[bytes] = []
        self.opened = self.slept = 0

    def transfer(self, data: bytes, count: int = 0) -> bytes:
        clocked = self.running and self.clock
        if count:
            return (self.regs[data[0]] | (tmc.PLLS if data[0] == tmc.STATUS and clocked else 0)).to_bytes(count, "big")
        self.writes.append(data)
        self.regs[data[0]] = int.from_bytes(data[1:], "big")
        iomem = self.regs[tmc.CF_CONTROLS] == 0b0111  # not in reset, the DSP would clear the bit
        if clocked and data == bytes([tmc.CF_MEM, 0, 0, 1]) and self.regs[tmc.CF_MAD] == 0x8100 and iomem:
            self.regs[tmc.STATUS] |= tmc.ACS
        return b""

    def popen(self, *_: object, **__: object) -> Watch:
        self.running, self.opened = True, self.opened + 1
        return self

    def sleep(self, seconds: float) -> None:
        assert self.writes == []
        self.slept += 1

    def terminate(self) -> None:
        self.running = False

    def wait(self, timeout: float) -> None:
        pass


def run(monkeypatch: pytest.MonkeyPatch, watch: Watch) -> str:
    monkeypatch.setattr(tmc, "transfer", watch.transfer)
    monkeypatch.setattr(tmc, "streaming", lambda: watch.running)
    monkeypatch.setattr(tmc.subprocess, "Popen", watch.popen)
    monkeypatch.setattr(tmc.time, "sleep", watch.sleep)
    problem: str = tmc.main()
    return problem


def test_idle_card_plays_silence_and_ends_it(monkeypatch: pytest.MonkeyPatch) -> None:
    watch = Watch(streaming=False)
    assert run(monkeypatch, watch) == ""
    assert watch.regs[tmc.STATUS] & tmc.ACS
    assert (watch.opened, watch.slept, watch.running) == (1, 1, False)


def test_running_stream_is_used_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    watch = Watch(streaming=True)
    assert run(monkeypatch, watch) == "" and (watch.opened, watch.slept) == (0, 0)


def test_no_clock_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    watch = Watch(streaming=False, clock=False)
    assert "no clock" in run(monkeypatch, watch) and watch.writes == [] and not watch.running
